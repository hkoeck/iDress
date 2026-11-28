-- Dresses, skirts and coats become categories of their own. Existing garments
-- move by their type name (German or English); anything else stays and can be
-- changed in the app. SQLite's lower() is ASCII only, enough for these words.
UPDATE garment SET category = 'dress'
 WHERE category = 'onepiece'
   AND (lower(subcategory) LIKE '%kleid' OR lower(subcategory) LIKE '%dress'
        OR lower(subcategory) LIKE '%gown' OR lower(subcategory) LIKE '%robe');
UPDATE garment SET category = 'skirt'
 WHERE category = 'bottom'
   AND (lower(subcategory) LIKE '%rock' OR lower(subcategory) LIKE '%skirt');
UPDATE garment SET category = 'coat'
 WHERE category = 'outer'
   AND (lower(subcategory) LIKE '%mantel' OR lower(subcategory) LIKE '%coat'
        OR lower(subcategory) = 'parka')
   AND lower(subcategory) NOT LIKE '%waistcoat' AND lower(subcategory) NOT LIKE '%petticoat';
