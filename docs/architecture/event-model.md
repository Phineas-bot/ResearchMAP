# Event model

Domain events record completed business facts such as proposal decided, ResearchWork created, workflow transitioned, submission uploaded, compliance/similarity report ready, corrections requested, publication approved, collaboration requested or embargo expired.

Each persisted event carries a stable identifier, event type/version, aggregate identifier/version, actor and authorization context, occurrence time, correlation/causation identifiers, and minimal payload. Consumers are idempotent and record processing status. Sensitive document bodies and credentials never enter event payloads.

Events coordinate derived work; they are not a substitute for authorization or an excuse for hidden cross-module writes.
