* Minimal reproduction of the HiGHS 1.16.0 enumeration presolve bug (see README.md).
* 22 rows and 29 binary columns, reduced from g12m24-d4-s1.mps by deleting rows,
* columns, nonzeros and costs, and by relaxing one equation. Names follow the
* hop-indexed formulation: r_v (v is the centre), z_u_v_h (arc u->v at level h).
* Optimum 10 (27 feasible points, by enumeration). HiGHS 1.16.0 with presolve on
* reports Infeasible; with presolve off, or with the fix, it reports 10.
NAME repro
ROWS
 N obj
 L centre
 E node_2
 E node_6
 E node_8
 L arc_3_8_1
 L arc_6_9_1
 L arc_9_12_1
 L arc_11_12_1
 L arc_3_2_1
 L arc_3_2_2
 L arc_5_2_1
 L arc_6_2_1
 L arc_11_2_1
 L arc_11_2_2
 L arc_12_2_1
 L arc_12_2_2
 L arc_5_3_1
 L arc_7_3_1
 L arc_11_6_1
 L arc_11_6_2
 L arc_12_8_1
 L arc_12_8_2
COLUMNS
 MARKER 'MARKER' 'INTORG'
 r_2 centre 1
 r_2 node_2 1
 r_3 centre 1
 r_3 arc_3_8_1 -1
 r_3 arc_3_2_1 -1
 r_5 centre 1
 r_5 arc_5_2_1 -1
 r_5 arc_5_3_1 -1
 r_6 centre 1
 r_6 node_6 1
 r_6 arc_6_9_1 -1
 r_6 arc_6_2_1 -1
 r_7 centre 1
 r_7 arc_7_3_1 -1
 r_8 centre 1
 r_8 node_8 1
 r_9 centre 1
 r_9 arc_9_12_1 -1
 r_11 centre 1
 r_11 arc_11_12_1 -1
 r_11 arc_11_2_1 -1
 r_11 arc_11_6_1 -1
 r_12 centre 1
 r_12 arc_12_2_1 -1
 r_12 arc_12_8_1 -1
 z_3_8_1 obj 23
 z_3_8_1 node_8 1
 z_3_8_1 arc_3_8_1 1
 z_4_11_1 obj 10
 z_4_11_1 arc_11_2_2 -1
 z_4_11_1 arc_11_6_2 -1
 z_6_9_1 arc_6_9_1 1
 z_9_12_1 arc_9_12_1 1
 z_9_12_1 arc_12_8_2 -1
 z_11_12_1 obj 80
 z_11_12_1 arc_11_12_1 1
 z_11_12_1 arc_12_2_2 -1
 z_11_12_1 arc_12_8_2 -1
 z_3_2_1 obj 81
 z_3_2_1 node_2 1
 z_3_2_1 arc_3_2_1 1
 z_3_2_2 node_2 1
 z_3_2_2 arc_3_2_2 1
 z_5_2_1 node_2 1
 z_5_2_1 arc_5_2_1 1
 z_6_2_1 node_2 1
 z_6_2_1 arc_6_2_1 1
 z_11_2_1 node_2 1
 z_11_2_1 arc_11_2_1 1
 z_11_2_2 node_2 1
 z_11_2_2 arc_11_2_2 1
 z_12_2_1 node_2 1
 z_12_2_1 arc_12_2_1 1
 z_12_2_2 node_2 1
 z_12_2_2 arc_12_2_2 1
 z_5_3_1 obj 40
 z_5_3_1 arc_3_2_2 -1
 z_5_3_1 arc_5_3_1 1
 z_7_3_1 arc_3_2_2 -1
 z_7_3_1 arc_7_3_1 1
 z_9_6_2 obj 62
 z_9_6_2 node_6 1
 z_11_6_1 node_6 1
 z_11_6_1 arc_11_6_1 1
 z_11_6_2 node_6 1
 z_11_6_2 arc_11_6_2 1
 z_12_8_1 node_8 1
 z_12_8_1 arc_12_8_1 1
 z_12_8_2 node_8 1
 z_12_8_2 arc_12_8_2 1
 MARKER 'MARKER' 'INTEND'
RHS
 rhs centre 1
 rhs node_2 1
 rhs node_6 1
 rhs node_8 1
BOUNDS
 BV bnd r_2
 BV bnd r_3
 BV bnd r_5
 BV bnd r_6
 BV bnd r_7
 BV bnd r_8
 BV bnd r_9
 BV bnd r_11
 BV bnd r_12
 BV bnd z_3_8_1
 BV bnd z_4_11_1
 BV bnd z_6_9_1
 BV bnd z_9_12_1
 BV bnd z_11_12_1
 BV bnd z_3_2_1
 BV bnd z_3_2_2
 BV bnd z_5_2_1
 BV bnd z_6_2_1
 BV bnd z_11_2_1
 BV bnd z_11_2_2
 BV bnd z_12_2_1
 BV bnd z_12_2_2
 BV bnd z_5_3_1
 BV bnd z_7_3_1
 BV bnd z_9_6_2
 BV bnd z_11_6_1
 BV bnd z_11_6_2
 BV bnd z_12_8_1
 BV bnd z_12_8_2
ENDATA
