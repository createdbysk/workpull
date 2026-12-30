# Requirement 031 — Lane limits independent of per-column limits

Story: As the product owner, I want each lane to
hold its own limit on tickets in the lane at any
time, so that a low-priority lane cannot build
inventory ahead of the bottleneck and starve
attention from higher-priority work.

Scenario: lane at its limit does not admit any tickets
Given a lane at its lane limit
When the system pulls
Then no ticket enters that lane

Scenario: lane under its limit admits a ticket
Given a lane under its lane limit
When the system pulls
Then a ticket enters that lane

Scenario: ticket switches into a lane at its limit refuses
Given a lane at its lane limit
When a ticket switches lanes into that lane
within a working state
Then the system refuses

Scenario: lane limit inf admits without a limit
Given a lane limit declared inf
When the system pulls
Then tickets enter that lane
