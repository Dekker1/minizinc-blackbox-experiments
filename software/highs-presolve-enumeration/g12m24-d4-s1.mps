* Hop-indexed MIP of the diameter-constrained spanning tree instance g12m24-d4-s1
* (12 nodes, 24 edges, diameter 4) from blackbox-showcases prototype 15.
* r_v = 1 when node v is the centre; z_u_v_h = 1 when v hangs from u at level h.
* Optimum 293. HiGHS 1.16.0 with presolve on reports Infeasible.
NAME dcmst
ROWS
 N obj
 E centre
 E node_1
 E node_2
 E node_3
 E node_4
 E node_5
 E node_6
 E node_7
 E node_8
 E node_9
 E node_10
 E node_11
 E node_12
 L arc_1_3_1
 L arc_1_3_2
 L arc_1_5_1
 L arc_1_5_2
 L arc_1_7_1
 L arc_1_7_2
 L arc_1_10_1
 L arc_1_10_2
 L arc_2_3_1
 L arc_2_3_2
 L arc_2_5_1
 L arc_2_5_2
 L arc_2_6_1
 L arc_2_6_2
 L arc_2_11_1
 L arc_2_11_2
 L arc_2_12_1
 L arc_2_12_2
 L arc_3_5_1
 L arc_3_5_2
 L arc_3_7_1
 L arc_3_7_2
 L arc_3_8_1
 L arc_3_8_2
 L arc_3_10_1
 L arc_3_10_2
 L arc_4_7_1
 L arc_4_7_2
 L arc_4_9_1
 L arc_4_9_2
 L arc_4_10_1
 L arc_4_10_2
 L arc_4_11_1
 L arc_4_11_2
 L arc_5_9_1
 L arc_5_9_2
 L arc_6_9_1
 L arc_6_9_2
 L arc_6_11_1
 L arc_6_11_2
 L arc_7_11_1
 L arc_7_11_2
 L arc_8_12_1
 L arc_8_12_2
 L arc_9_12_1
 L arc_9_12_2
 L arc_11_12_1
 L arc_11_12_2
 L arc_3_1_1
 L arc_3_1_2
 L arc_5_1_1
 L arc_5_1_2
 L arc_7_1_1
 L arc_7_1_2
 L arc_10_1_1
 L arc_10_1_2
 L arc_3_2_1
 L arc_3_2_2
 L arc_5_2_1
 L arc_5_2_2
 L arc_6_2_1
 L arc_6_2_2
 L arc_11_2_1
 L arc_11_2_2
 L arc_12_2_1
 L arc_12_2_2
 L arc_5_3_1
 L arc_5_3_2
 L arc_7_3_1
 L arc_7_3_2
 L arc_8_3_1
 L arc_8_3_2
 L arc_10_3_1
 L arc_10_3_2
 L arc_7_4_1
 L arc_7_4_2
 L arc_9_4_1
 L arc_9_4_2
 L arc_10_4_1
 L arc_10_4_2
 L arc_11_4_1
 L arc_11_4_2
 L arc_9_5_1
 L arc_9_5_2
 L arc_9_6_1
 L arc_9_6_2
 L arc_11_6_1
 L arc_11_6_2
 L arc_11_7_1
 L arc_11_7_2
 L arc_12_8_1
 L arc_12_8_2
 L arc_12_9_1
 L arc_12_9_2
 L arc_12_11_1
 L arc_12_11_2
COLUMNS
 MARKER 'MARKER' 'INTORG'
 r_1 centre 1
 r_1 node_1 1
 r_1 arc_1_3_1 -1
 r_1 arc_1_5_1 -1
 r_1 arc_1_7_1 -1
 r_1 arc_1_10_1 -1
 r_2 centre 1
 r_2 node_2 1
 r_2 arc_2_3_1 -1
 r_2 arc_2_5_1 -1
 r_2 arc_2_6_1 -1
 r_2 arc_2_11_1 -1
 r_2 arc_2_12_1 -1
 r_3 centre 1
 r_3 node_3 1
 r_3 arc_3_5_1 -1
 r_3 arc_3_7_1 -1
 r_3 arc_3_8_1 -1
 r_3 arc_3_10_1 -1
 r_3 arc_3_1_1 -1
 r_3 arc_3_2_1 -1
 r_4 centre 1
 r_4 node_4 1
 r_4 arc_4_7_1 -1
 r_4 arc_4_9_1 -1
 r_4 arc_4_10_1 -1
 r_4 arc_4_11_1 -1
 r_5 centre 1
 r_5 node_5 1
 r_5 arc_5_9_1 -1
 r_5 arc_5_1_1 -1
 r_5 arc_5_2_1 -1
 r_5 arc_5_3_1 -1
 r_6 centre 1
 r_6 node_6 1
 r_6 arc_6_9_1 -1
 r_6 arc_6_11_1 -1
 r_6 arc_6_2_1 -1
 r_7 centre 1
 r_7 node_7 1
 r_7 arc_7_11_1 -1
 r_7 arc_7_1_1 -1
 r_7 arc_7_3_1 -1
 r_7 arc_7_4_1 -1
 r_8 centre 1
 r_8 node_8 1
 r_8 arc_8_12_1 -1
 r_8 arc_8_3_1 -1
 r_9 centre 1
 r_9 node_9 1
 r_9 arc_9_12_1 -1
 r_9 arc_9_4_1 -1
 r_9 arc_9_5_1 -1
 r_9 arc_9_6_1 -1
 r_10 centre 1
 r_10 node_10 1
 r_10 arc_10_1_1 -1
 r_10 arc_10_3_1 -1
 r_10 arc_10_4_1 -1
 r_11 centre 1
 r_11 node_11 1
 r_11 arc_11_12_1 -1
 r_11 arc_11_2_1 -1
 r_11 arc_11_4_1 -1
 r_11 arc_11_6_1 -1
 r_11 arc_11_7_1 -1
 r_12 centre 1
 r_12 node_12 1
 r_12 arc_12_2_1 -1
 r_12 arc_12_8_1 -1
 r_12 arc_12_9_1 -1
 r_12 arc_12_11_1 -1
 z_1_3_1 obj 4
 z_1_3_1 node_3 1
 z_1_3_1 arc_1_3_1 1
 z_1_3_1 arc_3_5_2 -1
 z_1_3_1 arc_3_7_2 -1
 z_1_3_1 arc_3_8_2 -1
 z_1_3_1 arc_3_10_2 -1
 z_1_3_1 arc_3_2_2 -1
 z_1_3_2 obj 4
 z_1_3_2 node_3 1
 z_1_3_2 arc_1_3_2 1
 z_1_5_1 obj 69
 z_1_5_1 node_5 1
 z_1_5_1 arc_1_5_1 1
 z_1_5_1 arc_5_9_2 -1
 z_1_5_1 arc_5_2_2 -1
 z_1_5_1 arc_5_3_2 -1
 z_1_5_2 obj 69
 z_1_5_2 node_5 1
 z_1_5_2 arc_1_5_2 1
 z_1_7_1 obj 85
 z_1_7_1 node_7 1
 z_1_7_1 arc_1_7_1 1
 z_1_7_1 arc_7_11_2 -1
 z_1_7_1 arc_7_3_2 -1
 z_1_7_1 arc_7_4_2 -1
 z_1_7_2 obj 85
 z_1_7_2 node_7 1
 z_1_7_2 arc_1_7_2 1
 z_1_10_1 obj 49
 z_1_10_1 node_10 1
 z_1_10_1 arc_1_10_1 1
 z_1_10_1 arc_10_3_2 -1
 z_1_10_1 arc_10_4_2 -1
 z_1_10_2 obj 49
 z_1_10_2 node_10 1
 z_1_10_2 arc_1_10_2 1
 z_2_3_1 obj 81
 z_2_3_1 node_3 1
 z_2_3_1 arc_2_3_1 1
 z_2_3_1 arc_3_5_2 -1
 z_2_3_1 arc_3_7_2 -1
 z_2_3_1 arc_3_8_2 -1
 z_2_3_1 arc_3_10_2 -1
 z_2_3_1 arc_3_1_2 -1
 z_2_3_2 obj 81
 z_2_3_2 node_3 1
 z_2_3_2 arc_2_3_2 1
 z_2_5_1 obj 51
 z_2_5_1 node_5 1
 z_2_5_1 arc_2_5_1 1
 z_2_5_1 arc_5_9_2 -1
 z_2_5_1 arc_5_1_2 -1
 z_2_5_1 arc_5_3_2 -1
 z_2_5_2 obj 51
 z_2_5_2 node_5 1
 z_2_5_2 arc_2_5_2 1
 z_2_6_1 obj 17
 z_2_6_1 node_6 1
 z_2_6_1 arc_2_6_1 1
 z_2_6_1 arc_6_9_2 -1
 z_2_6_1 arc_6_11_2 -1
 z_2_6_2 obj 17
 z_2_6_2 node_6 1
 z_2_6_2 arc_2_6_2 1
 z_2_11_1 obj 19
 z_2_11_1 node_11 1
 z_2_11_1 arc_2_11_1 1
 z_2_11_1 arc_11_12_2 -1
 z_2_11_1 arc_11_4_2 -1
 z_2_11_1 arc_11_6_2 -1
 z_2_11_1 arc_11_7_2 -1
 z_2_11_2 obj 19
 z_2_11_2 node_11 1
 z_2_11_2 arc_2_11_2 1
 z_2_12_1 obj 78
 z_2_12_1 node_12 1
 z_2_12_1 arc_2_12_1 1
 z_2_12_1 arc_12_8_2 -1
 z_2_12_1 arc_12_9_2 -1
 z_2_12_1 arc_12_11_2 -1
 z_2_12_2 obj 78
 z_2_12_2 node_12 1
 z_2_12_2 arc_2_12_2 1
 z_3_5_1 obj 40
 z_3_5_1 node_5 1
 z_3_5_1 arc_3_5_1 1
 z_3_5_1 arc_5_9_2 -1
 z_3_5_1 arc_5_1_2 -1
 z_3_5_1 arc_5_2_2 -1
 z_3_5_2 obj 40
 z_3_5_2 node_5 1
 z_3_5_2 arc_3_5_2 1
 z_3_7_1 obj 17
 z_3_7_1 node_7 1
 z_3_7_1 arc_3_7_1 1
 z_3_7_1 arc_7_11_2 -1
 z_3_7_1 arc_7_1_2 -1
 z_3_7_1 arc_7_4_2 -1
 z_3_7_2 obj 17
 z_3_7_2 node_7 1
 z_3_7_2 arc_3_7_2 1
 z_3_8_1 obj 23
 z_3_8_1 node_8 1
 z_3_8_1 arc_3_8_1 1
 z_3_8_1 arc_8_12_2 -1
 z_3_8_2 obj 23
 z_3_8_2 node_8 1
 z_3_8_2 arc_3_8_2 1
 z_3_10_1 obj 58
 z_3_10_1 node_10 1
 z_3_10_1 arc_3_10_1 1
 z_3_10_1 arc_10_1_2 -1
 z_3_10_1 arc_10_4_2 -1
 z_3_10_2 obj 58
 z_3_10_2 node_10 1
 z_3_10_2 arc_3_10_2 1
 z_4_7_1 obj 78
 z_4_7_1 node_7 1
 z_4_7_1 arc_4_7_1 1
 z_4_7_1 arc_7_11_2 -1
 z_4_7_1 arc_7_1_2 -1
 z_4_7_1 arc_7_3_2 -1
 z_4_7_2 obj 78
 z_4_7_2 node_7 1
 z_4_7_2 arc_4_7_2 1
 z_4_9_1 obj 39
 z_4_9_1 node_9 1
 z_4_9_1 arc_4_9_1 1
 z_4_9_1 arc_9_12_2 -1
 z_4_9_1 arc_9_5_2 -1
 z_4_9_1 arc_9_6_2 -1
 z_4_9_2 obj 39
 z_4_9_2 node_9 1
 z_4_9_2 arc_4_9_2 1
 z_4_10_1 obj 2
 z_4_10_1 node_10 1
 z_4_10_1 arc_4_10_1 1
 z_4_10_1 arc_10_1_2 -1
 z_4_10_1 arc_10_3_2 -1
 z_4_10_2 obj 2
 z_4_10_2 node_10 1
 z_4_10_2 arc_4_10_2 1
 z_4_11_1 obj 10
 z_4_11_1 node_11 1
 z_4_11_1 arc_4_11_1 1
 z_4_11_1 arc_11_12_2 -1
 z_4_11_1 arc_11_2_2 -1
 z_4_11_1 arc_11_6_2 -1
 z_4_11_1 arc_11_7_2 -1
 z_4_11_2 obj 10
 z_4_11_2 node_11 1
 z_4_11_2 arc_4_11_2 1
 z_5_9_1 obj 9
 z_5_9_1 node_9 1
 z_5_9_1 arc_5_9_1 1
 z_5_9_1 arc_9_12_2 -1
 z_5_9_1 arc_9_4_2 -1
 z_5_9_1 arc_9_6_2 -1
 z_5_9_2 obj 9
 z_5_9_2 node_9 1
 z_5_9_2 arc_5_9_2 1
 z_6_9_1 obj 62
 z_6_9_1 node_9 1
 z_6_9_1 arc_6_9_1 1
 z_6_9_1 arc_9_12_2 -1
 z_6_9_1 arc_9_4_2 -1
 z_6_9_1 arc_9_5_2 -1
 z_6_9_2 obj 62
 z_6_9_2 node_9 1
 z_6_9_2 arc_6_9_2 1
 z_6_11_1 obj 15
 z_6_11_1 node_11 1
 z_6_11_1 arc_6_11_1 1
 z_6_11_1 arc_11_12_2 -1
 z_6_11_1 arc_11_2_2 -1
 z_6_11_1 arc_11_4_2 -1
 z_6_11_1 arc_11_7_2 -1
 z_6_11_2 obj 15
 z_6_11_2 node_11 1
 z_6_11_2 arc_6_11_2 1
 z_7_11_1 obj 7
 z_7_11_1 node_11 1
 z_7_11_1 arc_7_11_1 1
 z_7_11_1 arc_11_12_2 -1
 z_7_11_1 arc_11_2_2 -1
 z_7_11_1 arc_11_4_2 -1
 z_7_11_1 arc_11_6_2 -1
 z_7_11_2 obj 7
 z_7_11_2 node_11 1
 z_7_11_2 arc_7_11_2 1
 z_8_12_1 obj 77
 z_8_12_1 node_12 1
 z_8_12_1 arc_8_12_1 1
 z_8_12_1 arc_12_2_2 -1
 z_8_12_1 arc_12_9_2 -1
 z_8_12_1 arc_12_11_2 -1
 z_8_12_2 obj 77
 z_8_12_2 node_12 1
 z_8_12_2 arc_8_12_2 1
 z_9_12_1 obj 16
 z_9_12_1 node_12 1
 z_9_12_1 arc_9_12_1 1
 z_9_12_1 arc_12_2_2 -1
 z_9_12_1 arc_12_8_2 -1
 z_9_12_1 arc_12_11_2 -1
 z_9_12_2 obj 16
 z_9_12_2 node_12 1
 z_9_12_2 arc_9_12_2 1
 z_11_12_1 obj 80
 z_11_12_1 node_12 1
 z_11_12_1 arc_11_12_1 1
 z_11_12_1 arc_12_2_2 -1
 z_11_12_1 arc_12_8_2 -1
 z_11_12_1 arc_12_9_2 -1
 z_11_12_2 obj 80
 z_11_12_2 node_12 1
 z_11_12_2 arc_11_12_2 1
 z_3_1_1 obj 4
 z_3_1_1 node_1 1
 z_3_1_1 arc_3_1_1 1
 z_3_1_1 arc_1_5_2 -1
 z_3_1_1 arc_1_7_2 -1
 z_3_1_1 arc_1_10_2 -1
 z_3_1_2 obj 4
 z_3_1_2 node_1 1
 z_3_1_2 arc_3_1_2 1
 z_5_1_1 obj 69
 z_5_1_1 node_1 1
 z_5_1_1 arc_5_1_1 1
 z_5_1_1 arc_1_3_2 -1
 z_5_1_1 arc_1_7_2 -1
 z_5_1_1 arc_1_10_2 -1
 z_5_1_2 obj 69
 z_5_1_2 node_1 1
 z_5_1_2 arc_5_1_2 1
 z_7_1_1 obj 85
 z_7_1_1 node_1 1
 z_7_1_1 arc_7_1_1 1
 z_7_1_1 arc_1_3_2 -1
 z_7_1_1 arc_1_5_2 -1
 z_7_1_1 arc_1_10_2 -1
 z_7_1_2 obj 85
 z_7_1_2 node_1 1
 z_7_1_2 arc_7_1_2 1
 z_10_1_1 obj 49
 z_10_1_1 node_1 1
 z_10_1_1 arc_10_1_1 1
 z_10_1_1 arc_1_3_2 -1
 z_10_1_1 arc_1_5_2 -1
 z_10_1_1 arc_1_7_2 -1
 z_10_1_2 obj 49
 z_10_1_2 node_1 1
 z_10_1_2 arc_10_1_2 1
 z_3_2_1 obj 81
 z_3_2_1 node_2 1
 z_3_2_1 arc_3_2_1 1
 z_3_2_1 arc_2_5_2 -1
 z_3_2_1 arc_2_6_2 -1
 z_3_2_1 arc_2_11_2 -1
 z_3_2_1 arc_2_12_2 -1
 z_3_2_2 obj 81
 z_3_2_2 node_2 1
 z_3_2_2 arc_3_2_2 1
 z_5_2_1 obj 51
 z_5_2_1 node_2 1
 z_5_2_1 arc_5_2_1 1
 z_5_2_1 arc_2_3_2 -1
 z_5_2_1 arc_2_6_2 -1
 z_5_2_1 arc_2_11_2 -1
 z_5_2_1 arc_2_12_2 -1
 z_5_2_2 obj 51
 z_5_2_2 node_2 1
 z_5_2_2 arc_5_2_2 1
 z_6_2_1 obj 17
 z_6_2_1 node_2 1
 z_6_2_1 arc_6_2_1 1
 z_6_2_1 arc_2_3_2 -1
 z_6_2_1 arc_2_5_2 -1
 z_6_2_1 arc_2_11_2 -1
 z_6_2_1 arc_2_12_2 -1
 z_6_2_2 obj 17
 z_6_2_2 node_2 1
 z_6_2_2 arc_6_2_2 1
 z_11_2_1 obj 19
 z_11_2_1 node_2 1
 z_11_2_1 arc_11_2_1 1
 z_11_2_1 arc_2_3_2 -1
 z_11_2_1 arc_2_5_2 -1
 z_11_2_1 arc_2_6_2 -1
 z_11_2_1 arc_2_12_2 -1
 z_11_2_2 obj 19
 z_11_2_2 node_2 1
 z_11_2_2 arc_11_2_2 1
 z_12_2_1 obj 78
 z_12_2_1 node_2 1
 z_12_2_1 arc_12_2_1 1
 z_12_2_1 arc_2_3_2 -1
 z_12_2_1 arc_2_5_2 -1
 z_12_2_1 arc_2_6_2 -1
 z_12_2_1 arc_2_11_2 -1
 z_12_2_2 obj 78
 z_12_2_2 node_2 1
 z_12_2_2 arc_12_2_2 1
 z_5_3_1 obj 40
 z_5_3_1 node_3 1
 z_5_3_1 arc_5_3_1 1
 z_5_3_1 arc_3_7_2 -1
 z_5_3_1 arc_3_8_2 -1
 z_5_3_1 arc_3_10_2 -1
 z_5_3_1 arc_3_1_2 -1
 z_5_3_1 arc_3_2_2 -1
 z_5_3_2 obj 40
 z_5_3_2 node_3 1
 z_5_3_2 arc_5_3_2 1
 z_7_3_1 obj 17
 z_7_3_1 node_3 1
 z_7_3_1 arc_7_3_1 1
 z_7_3_1 arc_3_5_2 -1
 z_7_3_1 arc_3_8_2 -1
 z_7_3_1 arc_3_10_2 -1
 z_7_3_1 arc_3_1_2 -1
 z_7_3_1 arc_3_2_2 -1
 z_7_3_2 obj 17
 z_7_3_2 node_3 1
 z_7_3_2 arc_7_3_2 1
 z_8_3_1 obj 23
 z_8_3_1 node_3 1
 z_8_3_1 arc_8_3_1 1
 z_8_3_1 arc_3_5_2 -1
 z_8_3_1 arc_3_7_2 -1
 z_8_3_1 arc_3_10_2 -1
 z_8_3_1 arc_3_1_2 -1
 z_8_3_1 arc_3_2_2 -1
 z_8_3_2 obj 23
 z_8_3_2 node_3 1
 z_8_3_2 arc_8_3_2 1
 z_10_3_1 obj 58
 z_10_3_1 node_3 1
 z_10_3_1 arc_10_3_1 1
 z_10_3_1 arc_3_5_2 -1
 z_10_3_1 arc_3_7_2 -1
 z_10_3_1 arc_3_8_2 -1
 z_10_3_1 arc_3_1_2 -1
 z_10_3_1 arc_3_2_2 -1
 z_10_3_2 obj 58
 z_10_3_2 node_3 1
 z_10_3_2 arc_10_3_2 1
 z_7_4_1 obj 78
 z_7_4_1 node_4 1
 z_7_4_1 arc_7_4_1 1
 z_7_4_1 arc_4_9_2 -1
 z_7_4_1 arc_4_10_2 -1
 z_7_4_1 arc_4_11_2 -1
 z_7_4_2 obj 78
 z_7_4_2 node_4 1
 z_7_4_2 arc_7_4_2 1
 z_9_4_1 obj 39
 z_9_4_1 node_4 1
 z_9_4_1 arc_9_4_1 1
 z_9_4_1 arc_4_7_2 -1
 z_9_4_1 arc_4_10_2 -1
 z_9_4_1 arc_4_11_2 -1
 z_9_4_2 obj 39
 z_9_4_2 node_4 1
 z_9_4_2 arc_9_4_2 1
 z_10_4_1 obj 2
 z_10_4_1 node_4 1
 z_10_4_1 arc_10_4_1 1
 z_10_4_1 arc_4_7_2 -1
 z_10_4_1 arc_4_9_2 -1
 z_10_4_1 arc_4_11_2 -1
 z_10_4_2 obj 2
 z_10_4_2 node_4 1
 z_10_4_2 arc_10_4_2 1
 z_11_4_1 obj 10
 z_11_4_1 node_4 1
 z_11_4_1 arc_11_4_1 1
 z_11_4_1 arc_4_7_2 -1
 z_11_4_1 arc_4_9_2 -1
 z_11_4_1 arc_4_10_2 -1
 z_11_4_2 obj 10
 z_11_4_2 node_4 1
 z_11_4_2 arc_11_4_2 1
 z_9_5_1 obj 9
 z_9_5_1 node_5 1
 z_9_5_1 arc_9_5_1 1
 z_9_5_1 arc_5_1_2 -1
 z_9_5_1 arc_5_2_2 -1
 z_9_5_1 arc_5_3_2 -1
 z_9_5_2 obj 9
 z_9_5_2 node_5 1
 z_9_5_2 arc_9_5_2 1
 z_9_6_1 obj 62
 z_9_6_1 node_6 1
 z_9_6_1 arc_9_6_1 1
 z_9_6_1 arc_6_11_2 -1
 z_9_6_1 arc_6_2_2 -1
 z_9_6_2 obj 62
 z_9_6_2 node_6 1
 z_9_6_2 arc_9_6_2 1
 z_11_6_1 obj 15
 z_11_6_1 node_6 1
 z_11_6_1 arc_11_6_1 1
 z_11_6_1 arc_6_9_2 -1
 z_11_6_1 arc_6_2_2 -1
 z_11_6_2 obj 15
 z_11_6_2 node_6 1
 z_11_6_2 arc_11_6_2 1
 z_11_7_1 obj 7
 z_11_7_1 node_7 1
 z_11_7_1 arc_11_7_1 1
 z_11_7_1 arc_7_1_2 -1
 z_11_7_1 arc_7_3_2 -1
 z_11_7_1 arc_7_4_2 -1
 z_11_7_2 obj 7
 z_11_7_2 node_7 1
 z_11_7_2 arc_11_7_2 1
 z_12_8_1 obj 77
 z_12_8_1 node_8 1
 z_12_8_1 arc_12_8_1 1
 z_12_8_1 arc_8_3_2 -1
 z_12_8_2 obj 77
 z_12_8_2 node_8 1
 z_12_8_2 arc_12_8_2 1
 z_12_9_1 obj 16
 z_12_9_1 node_9 1
 z_12_9_1 arc_12_9_1 1
 z_12_9_1 arc_9_4_2 -1
 z_12_9_1 arc_9_5_2 -1
 z_12_9_1 arc_9_6_2 -1
 z_12_9_2 obj 16
 z_12_9_2 node_9 1
 z_12_9_2 arc_12_9_2 1
 z_12_11_1 obj 80
 z_12_11_1 node_11 1
 z_12_11_1 arc_12_11_1 1
 z_12_11_1 arc_11_2_2 -1
 z_12_11_1 arc_11_4_2 -1
 z_12_11_1 arc_11_6_2 -1
 z_12_11_1 arc_11_7_2 -1
 z_12_11_2 obj 80
 z_12_11_2 node_11 1
 z_12_11_2 arc_12_11_2 1
 MARKER 'MARKER' 'INTEND'
RHS
 rhs centre 1
 rhs node_1 1
 rhs node_2 1
 rhs node_3 1
 rhs node_4 1
 rhs node_5 1
 rhs node_6 1
 rhs node_7 1
 rhs node_8 1
 rhs node_9 1
 rhs node_10 1
 rhs node_11 1
 rhs node_12 1
BOUNDS
 BV bnd r_1
 BV bnd r_2
 BV bnd r_3
 BV bnd r_4
 BV bnd r_5
 BV bnd r_6
 BV bnd r_7
 BV bnd r_8
 BV bnd r_9
 BV bnd r_10
 BV bnd r_11
 BV bnd r_12
 BV bnd z_1_3_1
 BV bnd z_1_3_2
 BV bnd z_1_5_1
 BV bnd z_1_5_2
 BV bnd z_1_7_1
 BV bnd z_1_7_2
 BV bnd z_1_10_1
 BV bnd z_1_10_2
 BV bnd z_2_3_1
 BV bnd z_2_3_2
 BV bnd z_2_5_1
 BV bnd z_2_5_2
 BV bnd z_2_6_1
 BV bnd z_2_6_2
 BV bnd z_2_11_1
 BV bnd z_2_11_2
 BV bnd z_2_12_1
 BV bnd z_2_12_2
 BV bnd z_3_5_1
 BV bnd z_3_5_2
 BV bnd z_3_7_1
 BV bnd z_3_7_2
 BV bnd z_3_8_1
 BV bnd z_3_8_2
 BV bnd z_3_10_1
 BV bnd z_3_10_2
 BV bnd z_4_7_1
 BV bnd z_4_7_2
 BV bnd z_4_9_1
 BV bnd z_4_9_2
 BV bnd z_4_10_1
 BV bnd z_4_10_2
 BV bnd z_4_11_1
 BV bnd z_4_11_2
 BV bnd z_5_9_1
 BV bnd z_5_9_2
 BV bnd z_6_9_1
 BV bnd z_6_9_2
 BV bnd z_6_11_1
 BV bnd z_6_11_2
 BV bnd z_7_11_1
 BV bnd z_7_11_2
 BV bnd z_8_12_1
 BV bnd z_8_12_2
 BV bnd z_9_12_1
 BV bnd z_9_12_2
 BV bnd z_11_12_1
 BV bnd z_11_12_2
 BV bnd z_3_1_1
 BV bnd z_3_1_2
 BV bnd z_5_1_1
 BV bnd z_5_1_2
 BV bnd z_7_1_1
 BV bnd z_7_1_2
 BV bnd z_10_1_1
 BV bnd z_10_1_2
 BV bnd z_3_2_1
 BV bnd z_3_2_2
 BV bnd z_5_2_1
 BV bnd z_5_2_2
 BV bnd z_6_2_1
 BV bnd z_6_2_2
 BV bnd z_11_2_1
 BV bnd z_11_2_2
 BV bnd z_12_2_1
 BV bnd z_12_2_2
 BV bnd z_5_3_1
 BV bnd z_5_3_2
 BV bnd z_7_3_1
 BV bnd z_7_3_2
 BV bnd z_8_3_1
 BV bnd z_8_3_2
 BV bnd z_10_3_1
 BV bnd z_10_3_2
 BV bnd z_7_4_1
 BV bnd z_7_4_2
 BV bnd z_9_4_1
 BV bnd z_9_4_2
 BV bnd z_10_4_1
 BV bnd z_10_4_2
 BV bnd z_11_4_1
 BV bnd z_11_4_2
 BV bnd z_9_5_1
 BV bnd z_9_5_2
 BV bnd z_9_6_1
 BV bnd z_9_6_2
 BV bnd z_11_6_1
 BV bnd z_11_6_2
 BV bnd z_11_7_1
 BV bnd z_11_7_2
 BV bnd z_12_8_1
 BV bnd z_12_8_2
 BV bnd z_12_9_1
 BV bnd z_12_9_2
 BV bnd z_12_11_1
 BV bnd z_12_11_2
ENDATA
