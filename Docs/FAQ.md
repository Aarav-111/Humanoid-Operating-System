# FAQ

**What is HOS?** An open, LLM-powered operating system for humanoid robots, built by a student-led team at Prolabs Robotics in Bengaluru.

**Does it need a GPU?** No. The AI model runs through an API. A laptop and the robot assembly are enough.

**What does the robot cost?** The robot assembly costs under ₹3,000 (about US$31).

**How is HOS different from VLA models?** VLA models learn motions from demonstrations. HOS plans with a language model and acts with engineered skills that check their own results. See [Architecture](Architecture.md).

**Is the 93.8% LIBERO-PRO score real?** Every episode's result, video, plan and the frozen code are public. See the [write-up](../Benchmarks/LIBERO-PRO/K9D-v2/README.md#14-how-to-check-it).

**Is the comparison with VLAs fair?** It is not like-for-like: K9D-v2 also uses the simulator's depth images, which many treat as privileged for LIBERO, and a planning model called 69 times before the run (never during an episode). A colour-only run is in progress. The write-up lists every difference.

**What licence is it under?** Code: MIT. Hardware docs: CC BY-SA 4.0 and CERN-OHL-S-2.0. LIBERO-PRO data and paper: CC BY 4.0.

**How do I help?** See [Community](../Community).
