-- Anonymous feature counts (9 Dec 2026): how many times each feature of the app was used per day, and on how many
-- computers or browsers ("people": one per app per day that sent counts). The app sends them without its install ID,
-- so nothing here says who used what. `place` is desktop, web (citrello.app/app) or word (the Word add-in).
CREATE TABLE feature_counts (
  day TEXT NOT NULL,
  feature TEXT NOT NULL,
  place TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  people INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, feature, place)
);
