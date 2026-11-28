-- Bags leave the accessories and become a category of their own.
UPDATE garment SET category = 'bag'
 WHERE category = 'accessory'
   AND (lower(subcategory) LIKE '%tasche' OR lower(subcategory) LIKE '%bag'
        OR lower(subcategory) LIKE '%rucksack' OR lower(subcategory) LIKE '%backpack'
        OR lower(subcategory) LIKE '%clutch');
