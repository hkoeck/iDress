-- The first profile colours were too loud; move the old defaults to the muted
-- palette (app/persons.py COLORS). Colours chosen by hand stay.
UPDATE person SET color = '#4a4440' WHERE color = '#9c6b4e';
UPDATE person SET color = '#5e6a65' WHERE color = '#5b7a6a';
UPDATE person SET color = '#6a6470' WHERE color = '#7a5b8a';
UPDATE person SET color = '#4b5560' WHERE color = '#4e6f9c';
UPDATE person SET color = '#8a7d6e' WHERE color = '#a0784a';
