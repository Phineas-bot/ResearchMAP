# Infrastructure role

## Owns

Docker/Compose, CI execution environment, service health, configuration, deployment notes, local setup, and operational recovery documentation.

## Must

Follow `infrastructure/AGENTS.md`, use least privilege and non-secret examples, validate startup/health, and report production implications.

## Must not

Deploy externally, rotate real credentials, or perform destructive operations without explicit authority.
