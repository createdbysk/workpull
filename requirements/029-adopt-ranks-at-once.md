# Requirement 029 — Adopt ranks the ticket at once

Story: As the product owner, I adopt a ticket and it
takes its place in line at once. It ranks below every
ticket already in line. Every ticket on the board
holds a rank, and pull always knows the next ticket.

Scenario: Adopt into an empty state
Given an empty state
When the product owner adopts a ticket into it
Then the ticket stands first in line and a worker
can claim it

Scenario: Adopt behind tickets in line
Given tickets in line in a state
When the product owner adopts a new ticket
Then the new ticket joins behind them

Scenario: Adopt straight into a working state
Given a working state with tickets in line
When the product owner adopts a ticket straight
into it
Then the ticket joins behind that state's tickets

Scenario: Adopt a closed ticket
Given a closed ticket
When the product owner adopts it into Done
Then it takes a rank no other ticket on the board
holds
