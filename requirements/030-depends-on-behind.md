# Requirement 030 — Pull asks what B depends on that is behind B

Story: As the product owner, I want ticket B, which
depends on ticket A, to stand where A is not behind
B, so that B's ability to finish does not block on
an unfinished A.

Scenario: A is not behind B
Given ticket B depends on ticket A, and A is not
behind B
When the system pulls B
Then B moves

Scenario: A is behind B
Given ticket B depends on ticket A, and A is behind
B
When the system pulls B
Then the pull refuses and names A
