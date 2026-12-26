# Felix's Favorite Movies

A stack of DVDs showing my movie list: https://phil13fh.github.io/favorite_movies/

- `index.html` is the whole site. It reads `movies.xlsx` each time someone opens it.
- `movies.xlsx` is a copy of the workbook. Edit the original on the Mac, not this one, because the next save replaces it.
- `helper/publish_movies.py` runs on the Mac and uploads the workbook when it changes.
- `posters.json` holds the poster found for each movie on TMDB. The API key stays on the Mac and must never be added here.

## Adding movies

Add a movie to the workbook as usual and save. Nothing else needs to change: the helper uploads the workbook and looks up the poster, people and themes, and the map finds a spot for the movie.

- Each movie goes to the neighborhood that suits its themes and genres, and joins a road it has something in common with.
- A road takes 12 movies. After that, new ones start another road.
- When the city gets too wide, neighborhoods get more streets.
- Movies listed in `PLANNED` in `index.html` always keep their road. One that isn't listed can move to a better road as more movies arrive.
- A movie that is only on the Rating tab is matched by its title alone. Adding its row on the Movie List tab, with the year and length, makes the match certain.
- A movie that nothing is known about yet waits on a road called New Arrivals.

`tests/map_growth.mjs` adds up to 400 made-up movies to a copy of the page and checks that the map still works. Run it after changing how the map is laid out: `npm install --no-save playwright && npx playwright install chromium && node tests/map_growth.mjs`.

## The map

The Map tab groups movies by the themes, actors and directors they share. That data is in `links.json`, which the helper collects from TMDB. The neighborhoods, themes and road names are listed in `AREAS`, `THEMES`, `ROADS` and `PLANNED` in `index.html`.
