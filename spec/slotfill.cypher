// Stored slot fills. Generated from ui/slots.yaml. relate has no enum constraint: route membership is
// checked by the audit query and by SHACL.
CREATE GRAPH TYPE sovctx_slots {
  (:`SlotFill` => {
    `id` :: STRING IS KEY,
    `page` :: STRING NOT NULL,
    `slot` :: STRING NOT NULL,
    `fill` :: STRING NOT NULL,
    `query_or_rule` :: STRING NOT NULL,
    `as_of` :: DATE NOT NULL,
    `numeric` :: BOOLEAN NOT NULL
  })
};
// Audit (expect no rows):
// MATCH (f:SlotFill) WHERE NOT f.fill IN ['deterministic', 'dynamic', 'ai'] OR (f.fill = 'ai' AND f.numeric) RETURN f.id, f.fill;
