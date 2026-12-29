# Sources for the audit recipes

The [recipe template](../src/openlinx/skill/templates/references/recipes.md.j2)
contains the reviewed adaptations of these English guides. Both guides carry
the same MIT licence, copyright (c) 2026 bogzak. The complete notice appears
once in the installed `references/recipes.md`.

| Guide at the reviewed commit | Release | SHA-256 of the release ZIP |
|---|---|---|
| [seo-internal-links](https://github.com/bogzak/seo-internal-links/tree/a17f1dea8922c64b73e527b806c06405442693be) | v1.0.0-rc.4 | `2f3df798f138d2ba3464a2c1d9f90bec511b61180290ae42351d8845f05bf5ea` |
| [seo-indexability](https://github.com/bogzak/seo-indexability/tree/c92b43c31da5b1c043290e22e84284bc09b4f23d) | v1.0.0-rc.4 | `e205ba94a76429cd4a81eee493ac5a60408d11278101cf46e03e648b95576a0d` |

| Guide | File | SHA-256 of the original bytes |
|---|---|---|
| `seo-internal-links` | `references/reachability.md` | `5b897cd2f420cb5f814d48615f8c0094fdb613a9d8e99b133439841f8f1d364d` |
| `seo-indexability` | `references/robots.md` | `a64510e17cc0c27207f7b71739d52708237a7fe413f0e9b0ee16a26752d74932` |
| `seo-indexability` | `references/sitemap.md` | `c63d6f8674e7b6d13997be778f27eb2240d5c664fe2d5689e127da10ad51f277` |
| Both | `LICENSE` | `0c176aaeb8227365d3ce4350579bb751c8d3aab824dbf83c58b54df3170ca394` |

When updating a guide, verify the release archive and the original files
before editing the template. Review the changed passages and their notices,
update this inventory and the installed Source lines, then rerun the
[installed recipe tests](../tests/cli/test_skill_audit_recipes.py).
Keep the adaptations as literal Markdown. [Generation](skill.md#generation)
works offline from the checkout.
