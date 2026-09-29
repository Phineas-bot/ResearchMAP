# Dependency policy

Before adding a dependency:

1. State the capability gap and why existing platform or current dependencies are insufficient.
2. Check license compatibility, maintenance activity, security history, transitive size, runtime/platform support, and offline/local-development impact.
3. Prefer official clients and narrow, well-maintained libraries.
4. Pin through the project's lockfile and update the appropriate dependency scan.
5. Add tests around the adapter boundary so the dependency remains replaceable.
6. Record architecture-significant additions in an ADR.

Paid hosted AI services may be optional experiments only after explicit approval; the V1 core must remain locally runnable without them.

## Approved document parser

RM-032 pins pypdf 6.19.0 exactly in the dependency lock, installed only in the isolated
document parser image. Upstream security support follows the latest release and its
advisory history includes resource-exhaustion defects. The dependency therefore remains
behind the replaceable DocumentParser interface and the no-network, resource-limited
parser boundary described in the document-processing architecture.
