# Compressed RAR acceptance gate

This gate remains **pending** until two real fixtures are supplied: one genuinely compressed RAR4 and one genuinely compressed RAR5 containing a valid legacy Borion backup. Store/method-0 fixtures do not count.

Run `python tools/verify_compressed_rar_fixtures.py --rar4 <rar4> --rar5 <rar5> --report release/windows/evidence/rar-compressed.json` on the packaged Windows environment. Keep the report, backend binary hash/version, and redistribution/license evidence together. A parser capability probe alone is not acceptance.

Release approval additionally requires documenting the exact packaged extraction backend, its license, redistribution terms, source/version provenance, and a negative test showing encrypted/unsafe/traversal/duplicate archives fail closed.
