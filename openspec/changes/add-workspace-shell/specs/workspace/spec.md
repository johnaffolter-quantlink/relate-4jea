## ADDED Requirements

### Requirement: Three destinations
The page SHALL show Ask, Canvas and Review as its primary navigation. Every earlier view SHALL stay reachable from
its destination, from its hash and from the command palette.

#### Scenario: Old link
- WHEN a person opens `#law`, `#overview` or `#replay`
- THEN that view renders under Ask or Review with its name in the page header.

### Requirement: Shared workspace
Canvas cards, links, groups and reviews SHALL live in one Yjs document. Each user action SHALL be one undo step;
undo SHALL NOT revert changes that arrived from another tab, a file or an agent.

#### Scenario: Two tabs
- WHEN a person removes a card in one tab
- THEN the other open tab shows the removal without a reload.

#### Scenario: Freeze
- WHEN a person freezes cards and drags them
- THEN they keep their position, and the freeze survives a reload.

### Requirement: Workspace file
The `.sovws` file SHALL be readable and writable by the browser and by Python. Opening a file SHALL merge it.
Files with another magic line, schema or encoding SHALL be refused.

#### Scenario: Agent adds to the workspace
- WHEN an agent adds a card with `sovctx ws add` and a person opens the file on the canvas
- THEN the card appears, and nothing the person had is lost.

### Requirement: Review receipts
A canvas verdict SHALL store its evidence and a sha256 receipt over canonical JSON. `sovctx ws verify` SHALL
recompute every receipt.

#### Scenario: Verify a browser receipt in Python
- WHEN Python loads a file reviewed in the browser
- THEN every receipt verifies.

### Requirement: Bounded reads
Palette search SHALL wait for a pause in typing and run one parameterized query with a LIMIT. Pointer movement
SHALL NOT query the store.
