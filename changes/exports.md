# Spreadsheets and results sheets

The Business tab has a Spreadsheets panel with three CSV downloads:

- **Roster:** signed wrestlers (and anyone on loan) by popularity, with gender, weight class,
  alignment, popularity, morale, weekly salary, contract end and titles held.
- **Results:** every played match, oldest first: date, show, match type, stipulation, title,
  competitors, winners, finish, rating and minutes.
- **Shows:** every played show: date, type, venue, attendance, capacity, rating, TV rating, gate
  and PPV buys.

From and To dates narrow results and shows. These are the promotion's own books, so only
someone who can read the promotion gets them (a rival promoter gets 404). Cells that begin with
`=`, `+`, `-` or `@` get a leading apostrophe so a spreadsheet won't run them as formulas.
Each file holds at most 5,000 rows.

The show page has a button that saves the show as plain text: results with winners, finishes and
ratings once it has run, or the card so far before that. It reads the same data as the show page
and has the same reach.

Routes: `GET /game/federations/{id}/export/{roster,results,shows}.csv` (optional `since`,
`until` as YYYY-MM-DD, 422 otherwise) and `GET /game/shows/{id}/results-sheet`.
