# Felix's Favorite Movies

A stack of DVDs showing my movie list: https://phil13fh.github.io/favorite_movies/

- `index.html` is the whole site. It reads `movies.xlsx` each time someone opens it.
- `movies.xlsx` is a copy of the workbook. Edit the original on the Mac, not this one, because the next save replaces it.
- `helper/publish_movies.py` runs on the Mac and uploads the workbook when it changes.
- `posters.json` holds the poster found for each movie on TMDB. The API key stays on the Mac and must never be added here.
