---- MODULE Collapse ----
EXTENDS Naturals
CONSTANT Guard
VARIABLES revision, loaded, jobs
vars == <<revision, loaded, jobs>>
Init == revision = 0 /\ loaded = 0 /\ jobs = {}
Change == /\ revision < 4
          /\ revision' = revision + 1
          /\ loaded' = 0
          /\ UNCHANGED jobs
Request == /\ revision % 2 = 1
           /\ jobs' = jobs \cup {revision}
           /\ UNCHANGED <<revision, loaded>>
Publish == \E j \in jobs:
             /\ loaded' = IF Guard /\ j # revision THEN loaded ELSE j
             /\ jobs' = jobs \ {j}
             /\ UNCHANGED revision
Next == Change \/ Request \/ Publish \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars
Current == loaded = 0 \/ loaded = revision
====