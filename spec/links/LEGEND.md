# How these connect (plain words)

| Page words | Meaning | Graph | Direction | Count | Layer |
|---|---|---|---|---|---|
| Same thing | Two records describe one real entity | SAME_AS | both ways, stored once | many to many | aligned |
| Lines up with | A record maps to a shared standard entry | ALIGNED_TO | one way | many to one | aligned |
| Belongs to | A piece sits inside a whole | PART_OF | child to parent | many to one | raw |
| Owns a share of | One company holds stock in another | OWNS_STAKE_IN | owner to owned | many to many | derived |
| Stand-in for | A placeholder key for an entity | SURROGATE_FOR | one way | one to one | aligned |

Rules: every same-thing and lines-up link shows who made it (method), how sure (0 to 1) and a review state: proposed, confirmed, rejected. Nothing merges silently. Replaced-by and revised-by are not identity.
Check this: a proposed link is a lead, not a fact. Confirm before relying on it.
