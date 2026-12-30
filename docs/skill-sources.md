# Sources for the audit recipes

The [recipe template](../src/openlinx/skill/templates/references/recipes.md.j2)
contains the reviewed adaptations of these English guides. Both guides carry
the same MIT licence, copyright (c) 2026 bogzak. The [notice](../licenses/seo-guides-MIT.txt) ships
with the distribution. It also appears once in the installed
`references/recipes.md`, so a copied Skill retains the licence.

| Guide at the reviewed commit | Release | SHA-256 of the release ZIP |
|---|---|---|
| [seo-internal-links](https://github.com/bogzak/seo-internal-links/tree/215f8caae208ea8947848a642dabe1d5f51b371b) | [v1.0.0-rc.5](https://github.com/bogzak/seo-internal-links/releases/tag/v1.0.0-rc.5) | `beeafd70dd8ba84212bbd43051b3ed6582729ac198341aaacfb3ca224243c864` |
| [seo-indexability](https://github.com/bogzak/seo-indexability/tree/388c974cbb2587ca4227abefeadf7d447dbe4170) | [v1.0.0-rc.5](https://github.com/bogzak/seo-indexability/releases/tag/v1.0.0-rc.5) | `032e78429e2857c211147f409564fb96d08b72996bb659253f10e5080d967a03` |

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
