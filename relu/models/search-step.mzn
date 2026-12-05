% The step search of relu.mzn: the job, then the highest frequency, then the
% least fan, step by step. With Chuffed's -f this becomes free search.

solve :: step_search maximize total_level;
