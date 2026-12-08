-- Paste this entry inside the table in  ox_inventory/data/items.lua  (next to the other items),
-- and copy install/abg_c4.png into  ox_inventory/web/images/
-- (Arabic: الصق هذا داخل جدول ox_inventory/data/items.lua وانسخ الصورة إلى ox_inventory/web/images/)

    ['abg_c4'] = {
        label = 'C4',
        weight = 2500,
        stack = true,
        close = true,
        consume = 0,
        description = 'C4 device: carried with both hands, placed on a floor or wall, timer set on its screen.',
        client = { image = 'abg_c4.png', export = 'abg_c4.useItem' },
    },
