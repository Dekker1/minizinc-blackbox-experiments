/***
  @groupdef stdlib.lp_relax Automatic LP relaxation

  These annotations control the automatic LP relaxation, a local research
  extension of this MiniZinc build. When it is enabled (with `--lp-relax` or
  the solve annotation `lp_relax`), the compiler also compiles the model with
  the linear library, extracts the LP relaxation of the result, and adds one
  bounds propagator over the model's top-level variables that solves that LP
  with HiGHS at every node (`lp_relax_propagator.mzn`, which the compiler
  includes only then). Without it, every annotation here has no effect.

  An annotation binds tighter than any operator, so annotate a constraint
  that is not a call in parentheses: `constraint (x + y <= 1) :: lp_exclude`.
*/

/** @group stdlib.lp_relax
  Enable the automatic LP relaxation (on a solve item). `--no-lp-relax`
  overrides it.
*/
annotation lp_relax;

/** @group stdlib.lp_relax
  Enable the automatic LP relaxation (on a solve item) with \a options, a
  comma-separated list. `default=include` (the default) puts every constraint
  in the LP unless it is annotated `lp_exclude`; `default=exclude` puts only
  constraints annotated `lp_include`. `link=all` (the default) links every
  top-level integer and Boolean variable; `link=annotated` only those
  annotated `lp_link`. Either way, a variable that the CP model uses only to
  define it is not linked, since the link would keep it in the CP model;
  `link-unused` links it anyway (a diagnostic, which changes the CP model).
  `max-columns=n` (20000), `max-nonzeros=n` (400000) and `max-side-time=s`
  (30) bound the LP and its compilation; past them the LP is not added.
  `max-rcf-links=n` (1000): with more links, the propagator only bounds the
  objective. Other options (`rcf` or `bound`, `warm` or `cold`, `adapt`, ...)
  are passed to the propagator. Command-line options override these.
*/
annotation lp_relax(string: options);

/** @group stdlib.lp_relax
  Put this constraint (a constraint item or a Boolean subexpression) into the
  LP relaxation, overriding `default=exclude` and any enclosing
  `lp_exclude`.
*/
annotation lp_include;

/** @group stdlib.lp_relax
  Leave this constraint (a constraint item or a Boolean subexpression) out of
  the LP relaxation, overriding any enclosing `lp_include`. On a top-level
  variable declaration, leave its definition out (the variable keeps its
  declared domain). Leaving a constraint out only weakens the relaxation.
*/
annotation lp_exclude;

/** @group stdlib.lp_relax
  With `link=annotated`, link this top-level variable to its LP column.
*/
annotation lp_link;
