# Chicago L01 live evaluation

One authorized attempt ran against the PA-05C runtime with exact lookup enabled. The configured model was deepseek-v4-flash. The provider reported the model name deepseek-flash. This response label does not independently establish the served model version.

The outcome was incomplete after 62.231 seconds. The termination reason was budget_exhausted with detail main_model_call_limit. All 12 main attempts were used. No summary calls, retries or failovers occurred. The 120-second deadline was not reached.

The run reported 115,788 input tokens and 919 output tokens. Estimated model cost was $0.00753–$0.01507. Actual billing is unknown. Fourteen research HTTP requests were observed, comprising six geocoding, six places and two search requests. Summed provider latency was 50.174 seconds. This is the sum of individual request durations.

No draft was created. There were zero draft updates and zero validation tool calls. The runtime performed its final independent validation once and reported MISSING_DRAFT. Time to first valid draft is unavailable. Two required activities and four required facts remained insufficient, including opening hours and adult prices for both venues.

The action record contains two repeated tool requests and five blocked tool results. Both place-details calls returned web_only_unlocated. Several place requests returned empty results. The available structured evidence supports entity resolution and evidence availability problems alongside blocked tool selection and eventual model-call exhaustion. It does not establish a provider outage or a lifecycle timeout. The model did not reach draft construction. No independent factual quality score can be assigned to a missing draft.

The summary counts validation tool events separately from the runtime's final validation. Research HTTP counts exclude model requests. Checkpoints preserve the runtime projection and structured actions. No retry or second case was run.
