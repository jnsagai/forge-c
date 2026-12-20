# Research decisions

- Current `inspection/uspec_plan.py` allocates one UT per USPEC but caps IDs at 999. Expand consistently before grouped large-module verification.
- Existing `lrtx/swe4.py` author directly compiles and executes generated code; independent pre-execution case specification and implementation approval are required in the staged route.
- Existing `swe3_disposition.accepted_handoff` validates the upstream receipt and frozen evidence. Reuse it and require full REVIEW_CANDIDATE intended for SWE.4.
- Existing MCP tests build and execute together. A compile-only operation must reuse actual host backend configuration. Existing defect and upstream routes preserve vendor source authority.
- Existing dashboard renders cell progress generically. Use validated receipt projection and ten fixed stages.
- Parasoft C/C++test CT 2025.2 supports its integrated GoogleTest version; production edition/version and selected safety configuration must be checked. Codebeamer supports test steps via Excel/REST. Coverity reruns the exact source/build. Portable structured test specs and external IDs are preferable to manual transcription.
