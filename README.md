# abg_c4 — C4 تفجير المباني والجسور | C4 that brings down buildings and bridges

[![شاهد الشرح على يوتيوب | Watch the video](https://img.youtube.com/vi/wd7s87hCSsI/maxresdefault.jpg)](https://youtu.be/wd7s87hCSsI)

**الشرح الكامل بالفيديو | Full video (English subtitles):** https://youtu.be/wd7s87hCSsI

سكربت FiveM: جهاز C4 يحمله اللاعب بيديه، ويضعه على أي أرض أو جدار أو عمود، ويضبط المؤقت على شاشة الجهاز. اللاعبون الآخرون يقدرون يبطلونه بقص السلك الصحيح. وإذا انفجر بجانب مبنى أو جسر أو برج من الأهداف، ينهار بشكل واقعي مع غبار ونار ودخان.

*English summary below.*

---

## الجديد في الإصدار 1.5.0 | What's new in 1.5.0

![جسر San Andreas بعد السقوط | San Andreas Ave bridge after the fall](docs/images/update_sanandreas.jpg)

- **الجسور تسقط بدون أشياء مخفية:** السكربت صار يقص تصادم الخريطة بالنسخة التي يشغّلها السيرفر فعلاً (مع حزم الأونلاين). لم يعد في الفتحة جدار غير مرئي يصطدم به اللاعب أو المدني وهو يسقط. الإصلاح يشمل الأهداف القديمة أيضاً.
- **جسر San Andreas:** يسقط القوس بين البرجين كاملاً، بلا شبكة حديد واقفة. أعمدة الإنارة وصناديق الكهرباء والأقماع تسقط مع القطع التي تحتها.
- **السيارات والمارة:** بعد السقوط تُقفل الطرق وممرات المشي فوق الفتحة، وأي سيارة أو مدني بقي معلقاً في الهواء يسقط.
- **النار والدخان:** فوق الركام نفسه، لا في الهواء مكان السطح.
- **من بعيد:** الجسر لا يرجع كاملاً؛ النماذج البعيدة صارت بدون الجزء الساقط.

| | |
|---|---|
| ![Vinewood](docs/images/update_vinewood.jpg) | ![Steel arch bridge](docs/images/update_steel.jpg) |
| جسر Vinewood فوق الطريق السريع | الجسر الحديدي: القوسان في النهر والعمود الأوسط واقف |

![San Andreas والجسر الحديدي من فوق | San Andreas and the steel bridge from above](docs/images/update_sanandreas_steel_top.jpg)

**English:**
- Bridges fall with no invisible walls: collision is now cut from the map the server really runs (online map packs included), for every target, old ones too.
- San Andreas Ave bridge: the whole span between the towers falls, with no steel grid left standing. Street lamps, electric boxes and cones fall with the pieces under them.
- Traffic: roads and footpaths over a fallen span are closed, and cars or people left in the air drop.
- Fire and smoke sit on the rubble, not in the air where the deck was.
- From far away a fallen bridge no longer comes back whole.

**التحديث | Updating:** استبدل المجلد كاملاً، ثم أعد تشغيل السيرفر، ثم أغلق اللعبة وافتحها. Replace the whole folder, restart the server, then restart the game.

---

## المميزات

- جهاز C4 ثلاثي الأبعاد مصمم من الصفر: شاشة أرقام حقيقية، ضوء يومض، وصوت تنبيه يسرع آخر الثواني.
- الوضع على أي سطح: أرض، جدار، عمود، سقف. تدويره بعجلة الماوس.
- الإبطال: أربعة أسلاك (أحمر، أبيض، أصفر، أزرق). سلك واحد صحيح يختاره السيرفر عشوائياً ولا يُرسل للاعبين. السلك الخاطئ ينقص الوقت.
- انفجار بطبقات، ونار ودخان أسود يُرى من بعيد جداً.
- **25 هدفاً على الخريطة** تنهار: أبراج مياه، طاحونة، برج كهرباء، بيوت، كنيسة، مستودع، مصنع، جسور، وبرج FIB في وسط المدينة.
- في الجسور الكبيرة ينهار الجزء الأوسط فقط مكان الانفجار، وتبقى الأطراف والأبراج واقفة.
- كل شيء متزامن بين اللاعبين، ومن يدخل لاحقاً يرى المباني الساقطة كما هي.
- المباني الساقطة ترجع وحدها بعد 30 دقيقة (قابلة للتغيير).
- **كل الأوامر للأدمن فقط.** اللاعب العادي لا يقدر يسقط شيئاً إلا بالجهاز نفسه.

## المتطلبات

| المطلوب | ملاحظة |
|---|---|
| سيرفر FiveM مع OneSync | `set onesync on` |
| [ox_lib](https://github.com/overextended/ox_lib) | |
| [ox_inventory](https://github.com/overextended/ox_inventory) | يعمل مع Qbox وQBCore وESX ما دام المخزون ox_inventory |
| نسخة اللعبة | جُرّب على `sv_enforceGameBuild 3258` |

## التثبيت (5 خطوات)

1. حمّل الملفات وضع المجلد داخل `resources` باسم **`abg_c4`** بالضبط. لا تغيّر الاسم، لأن الغرض في المخزون يستدعي `abg_c4.useItem`.
2. في `server.cfg` أضف السطر بعد ox_lib وox_inventory:
   ```cfg
   ensure abg_c4
   ```
3. افتح `install/items.lua` وانسخ ما فيه داخل `ox_inventory/data/items.lua`.
4. انسخ الصورة `install/abg_c4.png` إلى `ox_inventory/web/images/`.
5. تأكد أن حسابك أدمن (في أغلب السيرفرات موجود مسبقاً). إذا لا، أضف في `server.cfg`:
   ```cfg
   add_ace group.admin command allow
   add_principal identifier.license:رقم_الرخصة_حقك group.admin
   ```

شغّل السيرفر. أول دخول يحمّل اللاعب ملفات الخريطة (نحو 270 ميجا) مرة واحدة.

## أوامر الأدمن

كل الأوامر محمية بمجموعة `group.admin`، وتقدر تغيّرها من `Config.AdminGroup`. تُكتب في الشات بـ `/` أو في كونسول F8 بدونها.

| الأمر | ماذا يفعل |
|---|---|
| `c4give [العدد] [رقم اللاعب]` | يعطي أجهزة C4 (افتراضياً جهاز واحد لك) |
| `c4targets` | يعرض قائمة الأهداف وحالتها (واقف / ساقط) |
| `c4tp <الهدف> [رقم النقطة]` | ينقلك بجانب هدف، عند نقطة دعم معينة |
| `c4fall <الهدف>` | يسقط الهدف فوراً بدون جهاز (للتجربة) |
| `c4fall <الهدف> 0 1` | يسقطه بدون انفجار ولا نار (للمشاهدة) |
| `c4reset <الهدف>` أو `c4reset all` | يرجّع الهدف واقفاً |
| `c4clear` | يحذف كل الأجهزة الموضوعة |
| `c4watch <الهدف> <المسافة>` | كاميرا تصوير ثابتة على الهدف (`c4watch <الهدف> 0` لإلغائها) |
| `c4look` / `c4view <المسافة>` | كاميرا على أقرب جهاز / على آخر دخان |

## طريقة اللعب

1. استخدم الغرض C4 من المخزون: تحمله بيديك ويظهر شبح شفاف مكان الوضع.
2. وجّه على أرض أو جدار، دوّر بعجلة الماوس، واضغط **E** أو كليك يسار.
3. اضبط المؤقت: الأسهم ↑↓ (±5 ثوانٍ) و←→ (±دقيقة)، ثم **Enter**.
4. للإبطال: اقترب واضغط **E**، حرّك الماوس على سلك، كليك يسار يقصه.

## الأهداف

لإسقاط الهدف، ضع الجهاز قريباً من نقاط الدعم في أسفله: الأرجل في الأبراج، والجدران في المباني، والدعامات في الجسور. الأوامر `c4tp <الهدف> 1` و`2` تنقلك لهذه النقاط.

| المعرّف | المكان |
|---|---|
| `tower_sandy` | برج مياه — Sandy Shores |
| `tower_port` | برج مياه — الميناء |
| `tower_mirror` | برج مياه — Mirror Park |
| `tank_port` | خزان مياه صغير — الميناء |
| `windmill_grapeseed` | طاحونة مزرعة — Grapeseed |
| `pylon_cypress` | برج كهرباء — Cypress Flats |
| `house_sandy` | بيت — Sandy Shores |
| `garage_alamo` | كراج — شمال بحيرة Alamo |
| `plant_harmony` | مصنع الحصى — Harmony |
| `antenna_sandy` | برج إرسال 94 متر — Sandy Shores |
| `bridge_river` | جسر القطار — غرب بحيرة Alamo |
| `bridge_span` | جسر القطار الصغير بجانبه |
| `bridge_culvert` | جسر طريق صغير |
| `ls_house_canal` | بيت على قنوات Vespucci |
| `ls_tacoshop` | محل التاكو — Strawberry |
| `ls_church` | الكنيسة — Davis |
| `ls_warehouse` | مستودع — El Burro Heights |
| `ls_watertower` | برج مياه — Murrieta Heights |
| `ls_bridge_canal` | جسر قناة — Vespucci |
| `ls_bridge_rail` | جسر القطار على نهر لوس سانتوس |
| `ls_bridge_river` | جسر الطريق الكبير على نهر لوس سانتوس |
| `ls_bridge_vinewood` | جسر القوس فوق الطريق السريع — Vinewood (ينهار القوس الأوسط) |
| `ls_bridge_sanandreas` | جسر San Andreas Ave بالأبراج الحجرية على نهر لوس سانتوس (ينهار القوس بين البرجين) |
| `ls_bridge_steel` | الجسر الحديدي بقوسين على نهر لوس سانتوس (ينهار القوس الذي عليه الجهاز، والجهاز على العمود الأوسط يسقط القوسين) |
| `ls_fib_tower` | برج FIB — وسط المدينة (يحتاج جهازين: النقطة 1 والنقطة 2) |

## الإعدادات

| الملف | ماذا فيه |
|---|---|
| `shared/config.lua` | **الإعدادات الأساسية**: اللغة (`'ar'` أو `'en'`)، اسم الغرض، مجموعة الأدمن، حدود الأجهزة، المؤقت، الإبطال، وقت رجوع المباني، والنصوص |
| `shared/targets.lua` | الأهداف. لحذف هدف احذف قوسه `{ ... }` فقط |
| `shared/effects.lua` | متقدم: الانفجار والنار والدخان والانهيار. لا يلزم تعديله |

بعد أي تعديل اكتب في الكونسول: `restart abg_c4`

## تريد تطوّر السكربت أو تعدّله بالذكاء الاصطناعي؟

افتح الملف **[AI_GUIDE.md](AI_GUIDE.md)** وأعطه للذكاء الاصطناعي (ChatGPT أو Claude أو غيرهما) مع طلبك. فيه شرح كامل لطريقة عمل السكربت، ومكان كل شيء، وطريقة إضافة أهداف جديدة، وربطه بمخزون آخر أو بنظام بلاغات الشرطة، والأخطاء المعروفة التي يجب تجنبها.

## تنبيهات مهمة

- **تعارض مع خرائط أخرى:** السكربت يحمل نسخاً معدّلة من ملفات تصادم الخريطة الأصلية في مناطق الأهداف (Sandy Shores، Alamo، Harmony، Vespucci، Strawberry، Davis، El Burro، Murrieta، نهر لوس سانتوس، شرق Vinewood فوق الطريق السريع، ووسط المدينة حول برج FIB). أي خريطة أخرى تعدّل الملفات نفسها ستتعارض معه. القائمة الكاملة في `stream/struct`.
- تعديل ملفات `stream` لا يظهر بإعادة تشغيل المورد؛ يلزم إغلاق اللعبة وفتحها.
- لا تعِد تشغيل المورد وهدف ساقط أمامك. اكتب `c4reset all` وابتعد أولاً، لأن اللعبة قد تنهار.

---

## English

**abg_c4** is a FiveM resource: a C4 device players carry with both hands, place on any floor, wall or pole, and arm with a timer set on the device's own screen. Others can defuse it by cutting the right wire. When it explodes next to one of the 25 map targets (water towers, a windmill, a pylon, houses, a church, a warehouse, a gravel plant, bridges and the downtown FIB tower), the structure collapses with dust, fire and smoke, synced for every player.

**Requirements:** OneSync, `ox_lib`, `ox_inventory` (works on Qbox, QBCore or ESX with ox_inventory). Tested on game build 3258.

**Install:**
1. Put the folder in `resources` named exactly `abg_c4`.
2. Add `ensure abg_c4` after ox_lib and ox_inventory.
3. Paste `install/items.lua` into `ox_inventory/data/items.lua`.
4. Copy `install/abg_c4.png` to `ox_inventory/web/images/`.

**Admin commands** (ACE group `Config.AdminGroup`, default `group.admin`; players can never use them):
- `c4give`, `c4targets`, `c4tp`
- `c4fall`, `c4reset`, `c4clear`
- `c4watch`, `c4look`, `c4view`

**Config:**
- `shared/config.lua`: settings and texts. Set `Config.Language = 'en'` for English.
- `shared/targets.lua`: the targets.
- `shared/effects.lua`: advanced effects.

**Developing it, or asking an AI to change it:** give the AI [AI_GUIDE.md](AI_GUIDE.md) with your request. It explains:
- the architecture and every file;
- how to add targets and how to swap the inventory;
- the known pitfalls.

**Map conflicts:** the resource ships edited copies of the game's static collision files around its targets (`stream/struct`). Other maps that edit the same files will conflict.

Credits and licences: [CREDITS.md](CREDITS.md) · Licence: [LICENSE](LICENSE)
