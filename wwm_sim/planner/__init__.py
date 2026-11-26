"""The planner: controllers, the champion stack, the MPC self-tuner and the race recorder.

These modules used to live in scripts/. They moved here so that all reusable source sits in one
package (wwm_sim/). Each old scripts/<name>.py is now a one-line alias to the module here, so
`import congestion_policies` in an experiment script still returns this exact module object
(flags set on it are seen everywhere) and `python scripts/<name>.py` still runs its CLI.
"""
