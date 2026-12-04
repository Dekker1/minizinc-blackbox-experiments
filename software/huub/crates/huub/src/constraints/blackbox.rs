//! Propagators for MiniZinc's experimental blackbox interface
//! (`experimental/blackbox.mzn`).
//!
//! Two constraints are supported, both for integer decision variables only:
//!
//! - [`BlackboxBounds`] (`blackbox_bounds`): a bounds propagator. The
//!   blackbox receives `[lb_1, ub_1, ..., lb_n, ub_n]` and returns tightened
//!   bounds in the same layout. Every bound change is explained by the static
//!   reason blueprint given in the model: for each variable and side, the list
//!   of input bounds (variable, lower/upper) on which the new bound depends.
//! - [`BlackboxValue`] (`blackbox`): a value propagator. Once all inputs are
//!   fixed, the blackbox computes the values of the outputs. The outputs are
//!   explained by the values of all inputs.
//!
//! Explanations are lazy: a propagated bound records a
//! [`DeferredReason`](crate::constraints::DeferredReason) and the blueprint is
//! only turned into literals when the SAT solver needs the reason, at which
//! point the solver state has been reverted to the moment of propagation.
//!
//! The blackbox itself is loaded from a shared library ([`BlackboxLibrary`])
//! with the C entry points `fzn_init`, `fzn_clone`, `fzn_free` and
//! `fzn_blackbox`.

use std::{
	ffi::{CString, c_char, c_void},
	fmt::{self, Debug},
	ptr,
	sync::Arc,
};

use libloading::Library;

use crate::{
	Conjunction, IntVal,
	actions::{InitActions, IntPropCond, PostingActions, PropagationActions, ReasoningEngine},
	constraints::{Constraint, IntModelActions, IntSolverActions, Propagator, SimplificationStatus},
	lower::{LoweringContext, LoweringError},
	solver::queue::PriorityLevel,
};

/// `void* fzn_init(const char** args, size_t args_size)`
type FznInit = unsafe extern "C" fn(*const *const c_char, usize) -> *mut c_void;
/// `void* fzn_clone(void* instance)`
type FznClone = unsafe extern "C" fn(*mut c_void) -> *mut c_void;
/// `void fzn_free(void* instance)`
type FznFree = unsafe extern "C" fn(*mut c_void);
/// `void fzn_blackbox(void*, const int64_t*, size_t, const double*, size_t,
/// int64_t*, size_t, double*, size_t)`
type FznBlackbox = unsafe extern "C" fn(
	*mut c_void,
	*const i64,
	usize,
	*const f64,
	usize,
	*mut i64,
	usize,
	*mut f64,
	usize,
);

/// Which bound of a variable a blueprint literal refers to.
#[derive(Clone, Copy, Debug, Eq, Hash, PartialEq)]
pub enum BlueprintBound {
	/// The lower bound (MiniZinc `PR_LB`, encoded as 1).
	Lower,
	/// The upper bound (MiniZinc `PR_UB`, encoded as 2).
	Upper,
}

/// Static reason blueprint of a [`BlackboxBounds`] constraint.
///
/// Entry `2 * i` lists the input bounds that explain a new lower bound of
/// variable `i`, entry `2 * i + 1` those that explain a new upper bound.
pub type Blueprint = Arc<[Box<[(u32, BlueprintBound)]>]>;

/// A shared library that implements a blackbox function.
pub struct BlackboxLibrary {
	/// Path the library was loaded from (for debugging output).
	path: String,
	/// `fzn_init`, if exported.
	init: Option<FznInit>,
	/// `fzn_clone`, required if `fzn_init` is exported.
	clone: Option<FznClone>,
	/// `fzn_free`, if exported.
	free: Option<FznFree>,
	/// `fzn_blackbox`, the only required entry point.
	blackbox: FznBlackbox,
	/// The loaded library. Kept alive as long as any function pointer above
	/// may be called.
	_lib: Library,
}

/// One instance of a blackbox function: the value returned by `fzn_init` (or
/// `fzn_clone`) together with the library that created it.
///
/// Cloning an instance calls `fzn_clone`, dropping it calls `fzn_free`, so
/// every copy of a propagator owns its own instance.
pub struct BlackboxInstance {
	/// Library implementing the blackbox function.
	lib: Arc<BlackboxLibrary>,
	/// Opaque instance pointer (null if the library has no `fzn_init`).
	ptr: *mut c_void,
}

/// Bounds propagator for the `blackbox_bounds` constraint.
#[derive(Clone, Debug)]
pub struct BlackboxBounds<I> {
	/// Decision variables, in the order the blackbox expects.
	pub(crate) vars: Vec<I>,
	/// Static reason blueprint.
	pub(crate) blueprint: Blueprint,
	/// Blackbox instance.
	pub(crate) instance: BlackboxInstance,
	/// Input buffer, `[lb_1, ub_1, ..., lb_n, ub_n]`.
	input: Vec<i64>,
	/// Output buffer, same layout as `input`.
	output: Vec<i64>,
}

/// Value propagator for the `blackbox` constraint.
#[derive(Clone, Debug)]
pub struct BlackboxValue<I> {
	/// Input decision variables.
	pub(crate) inputs: Vec<I>,
	/// Output decision variables.
	pub(crate) outputs: Vec<I>,
	/// Blackbox instance.
	pub(crate) instance: BlackboxInstance,
}

impl BlackboxLibrary {
	/// Load the shared library `name`. Like Gecode and Chuffed, the name is
	/// tried as given and then with the platform prefix and suffix.
	pub fn load(name: &str) -> Result<Arc<Self>, String> {
		let mut candidates = vec![name.to_owned()];
		let (dir, base) = match name.rfind('/') {
			Some(i) => (&name[..=i], &name[i + 1..]),
			None => ("", name),
		};
		for suffix in [std::env::consts::DLL_SUFFIX] {
			candidates.push(format!("{name}{suffix}"));
			if !base.starts_with("lib") {
				candidates.push(format!("{dir}lib{base}{suffix}"));
			}
		}
		let mut first_err = None;
		let lib = candidates
			.iter()
			.find_map(|c| {
				// SAFETY: loading a library runs its initialisers. The user
				// asked for this library explicitly in the model.
				match unsafe { Library::new(c) } {
					Ok(lib) => Some(lib),
					Err(e) => {
						first_err.get_or_insert(e.to_string());
						None
					}
				}
			})
			.ok_or_else(|| {
				format!(
					"unable to open blackbox library `{name}': {}",
					first_err.unwrap_or_default()
				)
			})?;
		// SAFETY: the symbol types follow the MiniZinc blackbox C ABI.
		unsafe {
			let blackbox = *lib
				.get::<FznBlackbox>(b"fzn_blackbox\0")
				.map_err(|e| format!("blackbox library `{name}' lacks `fzn_blackbox': {e}"))?;
			let init = lib.get::<FznInit>(b"fzn_init\0").ok().map(|s| *s);
			let clone = lib.get::<FznClone>(b"fzn_clone\0").ok().map(|s| *s);
			let free = lib.get::<FznFree>(b"fzn_free\0").ok().map(|s| *s);
			if init.is_some() && clone.is_none() {
				return Err(format!(
					"blackbox library `{name}' exports `fzn_init' but not `fzn_clone'"
				));
			}
			Ok(Arc::new(Self {
				path: name.to_owned(),
				init,
				clone,
				free,
				blackbox,
				_lib: lib,
			}))
		}
	}

	/// Create a new instance by calling `fzn_init` with the given arguments.
	pub fn instantiate(self: &Arc<Self>, args: &[String]) -> Result<BlackboxInstance, String> {
		let ptr = match self.init {
			Some(init) => {
				let args: Vec<CString> = args
					.iter()
					.map(|a| CString::new(a.as_str()))
					.collect::<Result<_, _>>()
					.map_err(|_| "blackbox argument contains a NUL byte".to_owned())?;
				let argv: Vec<*const c_char> = args.iter().map(|a| a.as_ptr()).collect();
				// SAFETY: argv and the strings it points to outlive the call.
				unsafe { init(argv.as_ptr(), argv.len()) }
			}
			None => ptr::null_mut(),
		};
		Ok(BlackboxInstance {
			lib: Arc::clone(self),
			ptr,
		})
	}
}

impl Debug for BlackboxLibrary {
	fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
		f.debug_struct("BlackboxLibrary")
			.field("path", &self.path)
			.finish_non_exhaustive()
	}
}

impl BlackboxInstance {
	/// Run the blackbox function on integer inputs, writing integer outputs.
	pub fn run(&mut self, input: &[i64], output: &mut [i64]) {
		let no_float_in: [f64; 0] = [];
		let mut no_float_out: [f64; 0] = [];
		// SAFETY: the buffers are valid for the given lengths, and the
		// instance is used by one thread at a time (it is not `Send`).
		unsafe {
			(self.lib.blackbox)(
				self.ptr,
				input.as_ptr(),
				input.len(),
				no_float_in.as_ptr(),
				0,
				output.as_mut_ptr(),
				output.len(),
				no_float_out.as_mut_ptr(),
				0,
			);
		}
	}
}

impl Clone for BlackboxInstance {
	fn clone(&self) -> Self {
		let ptr = match self.lib.clone {
			Some(clone) if !self.ptr.is_null() => {
				// SAFETY: `ptr` was returned by `fzn_init` or `fzn_clone`.
				unsafe { clone(self.ptr) }
			}
			_ => self.ptr,
		};
		Self {
			lib: Arc::clone(&self.lib),
			ptr,
		}
	}
}

impl Debug for BlackboxInstance {
	fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
		f.debug_struct("BlackboxInstance")
			.field("lib", &self.lib)
			.field("ptr", &self.ptr)
			.finish()
	}
}

impl Drop for BlackboxInstance {
	fn drop(&mut self) {
		if let Some(free) = self.lib.free
			&& self.lib.init.is_some()
			&& !self.ptr.is_null()
		{
			// SAFETY: `ptr` was returned by `fzn_init` or `fzn_clone` and is
			// freed exactly once.
			unsafe { free(self.ptr) };
		}
	}
}

impl BlueprintBound {
	/// Decode the MiniZinc `PropBnd` encoding (1 = `PR_LB`, 2 = `PR_UB`).
	pub fn from_code(code: IntVal) -> Option<Self> {
		match code {
			1 => Some(Self::Lower),
			2 => Some(Self::Upper),
			_ => None,
		}
	}
}

/// Parse the flat reason array of `fzn_blackbox_bounds` into a [`Blueprint`]
/// for `n` variables.
///
/// The flat reason is one entry per variable: `[idx, |R_lb|, (var, bnd)...,
/// |R_ub|, (var, bnd)...]`, with 1-based variable indices.
pub fn parse_blueprint(n: usize, flat: &[IntVal]) -> Result<Blueprint, String> {
	let mut bp: Vec<Option<Box<[(u32, BlueprintBound)]>>> = vec![None; 2 * n];
	let mut it = flat.iter().copied();
	let mut next = |what: &str| {
		it.next()
			.ok_or_else(|| format!("malformed blackbox reason: missing {what}"))
	};
	let index = |v: IntVal| -> Result<usize, String> {
		if v >= 1 && (v as usize) <= n {
			Ok(v as usize - 1)
		} else {
			Err(format!("malformed blackbox reason: variable index {v} out of range"))
		}
	};
	let mut entries = 0;
	while entries < n {
		let idx = index(next("explained variable")?)?;
		for side in 0..2 {
			let len = next("literal count")?;
			if len < 0 {
				return Err("malformed blackbox reason: negative literal count".to_owned());
			}
			let mut lits = Vec::with_capacity(len as usize);
			for _ in 0..len {
				let var = index(next("literal variable")?)?;
				let bnd = BlueprintBound::from_code(next("literal bound")?)
					.ok_or_else(|| "malformed blackbox reason: invalid bound code".to_owned())?;
				lits.push((var as u32, bnd));
			}
			if bp[2 * idx + side].replace(lits.into_boxed_slice()).is_some() {
				return Err(format!(
					"malformed blackbox reason: variable {} explained twice",
					idx + 1
				));
			}
		}
		entries += 1;
	}
	if next("").is_ok() {
		return Err("malformed blackbox reason: trailing data".to_owned());
	}
	Ok(bp.into_iter().map(Option::unwrap).collect())
}

impl<I> BlackboxBounds<I> {
	/// Create a new [`BlackboxBounds`] constraint.
	pub fn new(vars: Vec<I>, blueprint: Blueprint, instance: BlackboxInstance) -> Self {
		let n = vars.len();
		debug_assert_eq!(blueprint.len(), 2 * n);
		Self {
			vars,
			blueprint,
			instance,
			input: vec![0; 2 * n],
			output: vec![0; 2 * n],
		}
	}
}

impl<E, I> Constraint<E> for BlackboxBounds<I>
where
	E: ReasoningEngine,
	I: IntModelActions<E>,
{
	fn simplify(
		&mut self,
		ctx: &mut E::PropagationContext<'_>,
	) -> Result<SimplificationStatus, E::Conflict> {
		self.propagate(ctx)?;
		Ok(SimplificationStatus::NoFixpoint)
	}

	fn to_solver(&self, slv: &mut LoweringContext<'_>) -> Result<(), LoweringError> {
		let vars = self
			.vars
			.iter()
			.map(|v| slv.solver_view(v.clone().into()))
			.collect();
		slv.add_propagator(Box::new(BlackboxBounds::new(
			vars,
			Arc::clone(&self.blueprint),
			self.instance.clone(),
		)));
		Ok(())
	}
}

impl<E, I> Propagator<E> for BlackboxBounds<I>
where
	E: ReasoningEngine,
	I: IntSolverActions<E>,
{
	fn explain(
		&mut self,
		ctx: &mut E::ExplanationContext<'_>,
		_: E::Atom,
		data: u64,
	) -> Conjunction<E::Atom> {
		// The solver state is reverted to the moment of propagation, so the
		// current bound literals are those the blackbox saw (or stronger ones
		// set earlier by this same propagation call).
		self.blueprint[data as usize]
			.iter()
			.map(|&(v, b)| match b {
				BlueprintBound::Lower => self.vars[v as usize].min_lit(ctx),
				BlueprintBound::Upper => self.vars[v as usize].max_lit(ctx),
			})
			.collect()
	}

	fn initialize(&mut self, ctx: &mut E::InitializationContext<'_>) {
		ctx.set_priority(PriorityLevel::Lowest);
		// Subscribe only to the bounds mentioned in the blueprint, as Gecode
		// does. A bound that no blueprint mentions cannot change the result.
		let mut lower = vec![false; self.vars.len()];
		let mut upper = vec![false; self.vars.len()];
		for &(v, b) in self.blueprint.iter().flat_map(|r| r.iter()) {
			match b {
				BlueprintBound::Lower => lower[v as usize] = true,
				BlueprintBound::Upper => upper[v as usize] = true,
			}
		}
		for (i, v) in self.vars.iter().enumerate() {
			match (lower[i], upper[i]) {
				(true, true) => v.enqueue_when(ctx, IntPropCond::Bounds),
				(true, false) => v.enqueue_when(ctx, IntPropCond::LowerBound),
				(false, true) => v.enqueue_when(ctx, IntPropCond::UpperBound),
				(false, false) => {}
			}
		}
	}

	#[tracing::instrument(name = "blackbox_bounds", target = "solver", level = "trace", skip(self, ctx))]
	fn propagate(&mut self, ctx: &mut E::PropagationContext<'_>) -> Result<(), E::Conflict> {
		for (i, v) in self.vars.iter().enumerate() {
			let (lb, ub) = v.bounds(ctx);
			self.input[2 * i] = lb;
			self.input[2 * i + 1] = ub;
		}
		self.output.copy_from_slice(&self.input);
		self.instance.run(&self.input, &mut self.output);
		for (i, v) in self.vars.iter().enumerate() {
			let (lb, ub) = (self.output[2 * i], self.output[2 * i + 1]);
			if lb > v.min(ctx) {
				let reason = ctx.deferred_reason(2 * i as u64);
				v.tighten_min(ctx, lb, reason)?;
			}
			if ub < v.max(ctx) {
				let reason = ctx.deferred_reason(2 * i as u64 + 1);
				v.tighten_max(ctx, ub, reason)?;
			}
		}
		Ok(())
	}
}

impl<I> BlackboxValue<I> {
	/// Create a new [`BlackboxValue`] constraint.
	pub fn new(inputs: Vec<I>, outputs: Vec<I>, instance: BlackboxInstance) -> Self {
		Self {
			inputs,
			outputs,
			instance,
		}
	}
}

impl<E, I> Constraint<E> for BlackboxValue<I>
where
	E: ReasoningEngine,
	I: IntModelActions<E>,
{
	fn simplify(
		&mut self,
		ctx: &mut E::PropagationContext<'_>,
	) -> Result<SimplificationStatus, E::Conflict> {
		if self.inputs.iter().all(|v| v.val(ctx).is_some()) {
			self.propagate(ctx)?;
			return Ok(SimplificationStatus::Subsumed);
		}
		Ok(SimplificationStatus::NoFixpoint)
	}

	fn to_solver(&self, slv: &mut LoweringContext<'_>) -> Result<(), LoweringError> {
		let inputs = self
			.inputs
			.iter()
			.map(|v| slv.solver_view(v.clone().into()))
			.collect();
		let outputs = self
			.outputs
			.iter()
			.map(|v| slv.solver_view(v.clone().into()))
			.collect();
		slv.add_propagator(Box::new(BlackboxValue::new(
			inputs,
			outputs,
			self.instance.clone(),
		)));
		Ok(())
	}
}

impl<E, I> Propagator<E> for BlackboxValue<I>
where
	E: ReasoningEngine,
	I: IntSolverActions<E>,
{
	fn explain(
		&mut self,
		ctx: &mut E::ExplanationContext<'_>,
		_: E::Atom,
		_: u64,
	) -> Conjunction<E::Atom> {
		// [x >= v] /\ [x <= v] for every input; both bound literals exist.
		self.inputs
			.iter()
			.flat_map(|v| [v.min_lit(ctx), v.max_lit(ctx)])
			.collect()
	}

	fn initialize(&mut self, ctx: &mut E::InitializationContext<'_>) {
		ctx.set_priority(PriorityLevel::Lowest);
		for v in &self.inputs {
			v.enqueue_when(ctx, IntPropCond::Fixed);
		}
	}

	#[tracing::instrument(name = "blackbox_value", target = "solver", level = "trace", skip(self, ctx))]
	fn propagate(&mut self, ctx: &mut E::PropagationContext<'_>) -> Result<(), E::Conflict> {
		let mut input = Vec::with_capacity(self.inputs.len());
		for v in &self.inputs {
			match v.val(ctx) {
				Some(x) => input.push(x),
				None => return Ok(()),
			}
		}
		let mut output = vec![0; self.outputs.len()];
		self.instance.run(&input, &mut output);
		for (v, &x) in self.outputs.iter().zip(&output) {
			let reason = ctx.deferred_reason(0);
			v.tighten_min(ctx, x, reason)?;
			v.tighten_max(ctx, x, reason)?;
		}
		Ok(())
	}
}

#[cfg(test)]
mod tests {
	use crate::constraints::blackbox::{BlueprintBound, parse_blueprint};

	#[test]
	fn parses_blueprint() {
		// 3 variables, as in the time-dependent transition prototype.
		let flat = [
			1, 0, 2, 2, 1, 3, 2, //
			2, 0, 2, 1, 1, 3, 2, //
			3, 2, 1, 1, 2, 1, 0,
		];
		let bp = parse_blueprint(3, &flat).unwrap();
		assert_eq!(bp.len(), 6);
		assert!(bp[0].is_empty());
		assert_eq!(
			&*bp[1],
			&[(1, BlueprintBound::Lower), (2, BlueprintBound::Upper)]
		);
		assert_eq!(
			&*bp[4],
			&[(0, BlueprintBound::Lower), (1, BlueprintBound::Lower)]
		);
		assert!(parse_blueprint(3, &flat[..20]).is_err());
	}
}
