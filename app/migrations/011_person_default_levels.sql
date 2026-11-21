-- Dress-code level a person usually needs on workdays and at weekends, used
-- until a calendar says otherwise (the mocked calendar is gone).
ALTER TABLE person ADD COLUMN weekday_level INTEGER NOT NULL DEFAULT 3;
ALTER TABLE person ADD COLUMN weekend_level INTEGER NOT NULL DEFAULT 2;
