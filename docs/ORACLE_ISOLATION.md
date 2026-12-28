# Evaluator boundary

The investigator gateway and policy registry do not include evaluation or truth-reading tools. Agents receive public scenario objectives and observations. Hidden JSON/NPZ artifacts live in an evaluation-private directory and the evaluator is invoked only after an investigator reaches a frozen terminal status. Truth summary disclosure requires an existing evaluation id.

The current boundary is service/module and tool-gateway separation inside one application process and filesystem account. It prevents ordinary agent tool access, but is not process, OS-user, encryption-at-rest or hostile-code isolation. Do not run untrusted agent code in this process. A production deployment requiring adversarial separation needs a separate evaluator process, credential boundary and read-only frozen run export.
