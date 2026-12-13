-- abg_c4 - MAIN SETTINGS. Edit here, then restart the resource:  restart abg_c4
-- (Arabic: الإعدادات الأساسية. عدّل هنا ثم اكتب في الكونسول  restart abg_c4)
-- Times are in seconds unless the name ends in ms. Distances are in metres.
-- More files: shared/targets.lua (what can fall), shared/effects.lua (explosion, fire, smoke - advanced).
Config = {}

-- ===== basics | الأساسيات =====
Config.Language = 'ar'                 -- 'ar' Arabic or 'en' English (texts at the bottom of this file) | لغة النصوص
Config.Item = 'abg_c4'                 -- ox_inventory item name (see README: add it to ox_inventory/data/items.lua) | اسم الغرض
Config.AdminGroup = 'group.admin'      -- ACE group allowed to use every /c4... command. Players can never use them. | مجموعة الأدمن

-- ===== planting | وضع الجهاز =====
Config.PlaceDistance = 3.0             -- how far (sideways) the aimed spot may be | أبعد مسافة لوضع الجهاز
Config.CloseCameraWhileCarrying = true -- closer third-person camera while aiming | كاميرا أقرب أثناء الحمل
Config.Timer = { min = 15, max = 600, default = 60, step = 5, bigStep = 60 }   -- seconds the player can set | المؤقت بالثواني
Config.MaxActivePerPlayer = 3          -- armed devices one player may have at once | حد اللاعب الواحد
Config.MaxActiveTotal = 20             -- armed devices on the whole server | حد السيرفر كله
Config.MaxPerTarget = 6                -- armed devices on one target at once | حد الهدف الواحد
Config.PlantCooldown = 3               -- seconds between two plants by the same player | انتظار بين وضعين

-- ===== defusing (cut the right wire) | الإبطال بقص السلك الصحيح =====
Config.InspectDistance = 1.6           -- how close to look at the wires / pick a defused device up | مسافة فحص الأسلاك
Config.CutTime = 900                   -- ms the pliers take to cut a cable | مدة القص
Config.CutDistance = 2.0               -- server check: player must be this close to cut | مسافة القص (فحص السيرفر)
Config.WrongWirePenalty = 0.5          -- a wrong cable multiplies the time left by this | سلك خاطئ يضرب الوقت المتبقي في هذا
Config.MinTimeAfterPenalty = 3         -- never fewer seconds than this after a wrong cable | أقل وقت بعد سلك خاطئ
Config.DefusedPickupTime = 180         -- a defused device can be picked up (item back) for this long | مدة بقاء الجهاز المبطل

-- ===== fallen structures | المباني الساقطة =====
Config.RestoreAfter = 30 * 60          -- fallen targets stand up again after this many seconds (0 = only /c4reset) | وقت رجوع المبنى

-- ===== sound | الصوت =====
Config.Beep = { file = 'beep.ogg', range = 30.0, volume = 0.55, fastBelow = 10, fasterBelow = 3 }
Config.ArmSound = { file = 'arm.ogg', volume = 0.6 }

-- ===== drawing | الرسم =====
Config.StreamDistance = 150.0          -- devices further than this are not spawned on a client | مسافة ظهور الأجهزة
Config.DetailDistance = 35.0           -- display digits and blinking only this close | مسافة ظهور الأرقام

-- ===== texts shown to players | النصوص =====
Config.Texts = {
    ar = {
        carryHelp = '[E] أو [كليك يسار] وضع الجهاز هنا  \n[عجلة الماوس] تدوير  ·  [Shift] تدوير دقيق  \n[G] إرجاعه للحقيبة',
        tooFar = 'اقترب أكثر من المكان  \n[G] إرجاعه للحقيبة',
        noSurface = 'وجّه النقطة إلى أرض أو جدار أو عمود قريب  \n[G] إرجاعه للحقيبة',
        timerHelp = '[↑ / ↓] ±5 ثوانٍ  \n[← / →] ±1 دقيقة  \n[Enter] تأكيد  \n[Backspace] إلغاء',
        planted = 'تم تفعيل الجهاز',
        inspect = '[E] فحص الأسلاك',
        pickupHint = '[E] التقاط الجهاز',
        defuseHelp = 'حرّك الماوس على السلك  \n[كليك يسار] قصّه  \n[Backspace] رجوع',
        cableNames = { red = 'السلك الأحمر', white = 'السلك الأبيض', yellow = 'السلك الأصفر', blue = 'السلك الأزرق' },
        defused = 'تم إبطال الجهاز',
        wrong = 'سلك خاطئ! الوقت نقص',
        tooMany = 'وصلت للحد الأقصى من الأجهزة',
        targetFull = 'هذا الهدف عليه العدد الأقصى من الأجهزة',
        failed = 'تعذر وضع الجهاز هنا',
    },
    en = {
        carryHelp = '[E] or [Left click] place the device here  \n[Mouse wheel] rotate  ·  [Shift] fine rotate  \n[G] put it back',
        tooFar = 'Move closer to the spot  \n[G] put it back',
        noSurface = 'Aim at a nearby floor, wall or pole  \n[G] put it back',
        timerHelp = '[↑ / ↓] ±5 seconds  \n[← / →] ±1 minute  \n[Enter] confirm  \n[Backspace] cancel',
        planted = 'Device armed',
        inspect = '[E] inspect the wires',
        pickupHint = '[E] pick the device up',
        defuseHelp = 'Move the mouse over a wire  \n[Left click] cut it  \n[Backspace] back',
        cableNames = { red = 'Red wire', white = 'White wire', yellow = 'Yellow wire', blue = 'Blue wire' },
        defused = 'Device defused',
        wrong = 'Wrong wire! Time cut',
        tooMany = 'You reached the device limit',
        targetFull = 'This target already has the most devices allowed',
        failed = 'The device cannot be placed here',
    },
}
Config.Text = Config.Texts[Config.Language] or Config.Texts.en

-- print what the collapse clean-up does (pieces lowered onto their support, leftovers hidden) to the F8 console
Config.Debug = false
