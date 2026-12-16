Rea# Basit CRM Data Migration Report

**Source Workbook:** `company_real_estate_master_v10_automation.xlsx` (Sheet: `قاعدة العقارات` + 19 Category/Area Tabs)  
**Location Authority:** `egypt-locations.json`  
**Total Rows Imported:** 302 (0 dropped, 0 exact duplicates merged; 1 near-duplicate pair flagged for manual review)  
**Validation Pass:** PASSED — 0 schema, enum, length, numeric, privacy, inventory, or Egyptian location catalog errors.

---

## 1. Summary Statistics

- **Total Properties:** `302`
- **Status:** `published`: `291` | `draft`: `11`
- **Availability:** `available`: `297` | `sold`: `5`
- **Transaction:** `sale`: `297` | `rent`: `5` (2 dual sale/rent units flagged via `custom__dual_transaction=true`)
- **AI Enabled:** `true`: `291` | `false`: `11`
- **Property Types:** `apartment`: 246, `building`: 34, `office`: 5, `land`: 5, `commercial`: 4, `duplex`: 3, `basement`: 2, `clinic`: 2, `house`: 1

---

## 2. Exact Column Mapping Table (Raw -> Basit CRM)

| Raw Column (`قاعدة العقارات`) | Target Basit CRM Column(s) | Transformation / Rule |
|---|---|---|
| Excel Row Number | `legacy_id` | `ROW-002` .. `ROW-303` (unique idempotent key) |
| `العنوان` | `title` | Normalized whitespace, max 160 chars; fixed `12م` typo on sold rows `ROW-271..273` to `145م` |
| `النوع` | `property_type` | `شقة`->`apartment`, `دوبلكس`->`duplex`, `بيت`->`building`/`house`, `مكتب / عيادة`->`office`/`clinic`, `محل`->`commercial`, `أرض`->`land`, `بدروم`->`basement` |
| `الحالة` + `عنوان العقار مفصل` | `transaction`, `availability`, `custom__dual_transaction` | `متاح`->`sale`/`available`, `متاح إيجار`->`rent`/`available`, `متاح بيع/إيجار`->`sale` + `custom__dual_transaction=true`; `تم بيعها`->`availability=sold`, `status=draft`, `ai_enabled=false` |
| `السعر` | `price`, `currency` | Western decimal digits only; `currency=EGP`; `ROW-157` corrected `1000000`->`10000000` per explicit ad text; suspect outliers (`ROW-065`, `ROW-066`, `ROW-077`, `ROW-104`) set to `draft` |
| `سعر المتر [تلقائي]` | `price_per_meter` | Computed `round(price / area, 2)` for valid sale rows |
| `المساحة` | `area`, `area_unit` | Western decimal digits only; `area_unit=m2` |
| `صافي المساحة` | `custom__net_area` | Preserved numeric net area |
| `الدور` | `floor` | Normalized (`الأرضي`->`G`, `الأول`..`الثالث عشر`->`1`..`13`, `السحري`, `كامل`) |
| `تقسيمة العقار` | `bedrooms`, `bathrooms`, `custom__unit_layout` | Extracted integer rooms/baths; preserved raw layout string |
| `التشطيب` + `نص الإعلان كامل` | `custom__finishing`, `furnishing` | Mapped `مفروش`/`بالفرش`->`furnished`, `بدون عفش`->`unfurnished`; kept finishing select values |
| `المرافق` | `custom__utilities` | Converted `+` delimiters to pipe-separated multiselect (`|`) |
| `تقسيط` + `ملاحظات` + `نص الإعلان كامل` | `down_payment`, `installments_years`, `custom__installment_avail` | Extracted down payment amount (from `%` or EGP) and installment years (`6 شهور`->`0.5`, `سنة`->`1`, `سنة ونصف`->`1.5`) |
| `المنطقة` + `عنوان العقار مفصل` | `city`, `address_district`, `address_area`, `address_street`, `address`, `custom__neighborhood` | Enforced strict 4-level path against `egypt-locations.json`; strictly comma-space joined |
| `تصالح/ رخصه` | `custom__legal_status` | Mapped to select options |
| `رقم المالك` | `custom__owner_phone` *(private)* | Western digits, fixed missing leading `0` on 10-digit mobiles, stripped from all client-facing fields |
| `ملاحظات` | `source`, `ai_instructions`, `custom__owner_name` *(private)*, `custom__internal_notes` *(private)*, `custom__building_floors`, `custom__build_year`, `custom__street_width` | Parsed broker names, building specs, Dubizzle source, and moved negotiation/commission guardrails to `ai_instructions` |
| `كود الإعلان` | `custom__building_code` | Preserved original building grouping code |
| `تاريخ الإضافة` | `custom__added_date` | `YYYY-MM-DD` (`2026-11-27`) |
| `لينك الميديا` | `custom__media_link` *(private)* | Ready for future Google Drive links |
| `نص الإعلان كامل` | `description`, `ad`, `delivery_year` | Stripped phones, broker names, commissions, shooting notes, and AI leak text; generated crisp WhatsApp-ready `ad` |
| 3 Type Tabs + 16 Area Tabs | `inventories` | Pipe-separated sub-inventory names matching `inventories_schema.json` verbatim |

---

## 3. Sub-Inventory Distribution (19 Inventories)

| Inventory Name | Property Count | Category Type |
|---|---|---|
| `الشقق` | 249 | Property Type Tab |
| `البيوت` | 35 | Property Type Tab |
| `تجاري وأراضي` | 18 | Property Type Tab |
| `تقسيم خطاب` | 33 | Geographic Area Tab |
| `تقسيم الزعفران` | 25 | Geographic Area Tab |
| `تقسيم أبو الليل` | 24 | Geographic Area Tab |
| `شارع الجلاء` | 18 | Geographic Area Tab |
| `حي الأشجار` | 17 | Geographic Area Tab |
| `أحمد ماهر` | 16 | Geographic Area Tab |
| `عبد السلام عارف` | 15 | Geographic Area Tab |
| `مدينة مبارك` | 14 | Geographic Area Tab |
| `سامية الجمل` | 13 | Geographic Area Tab |
| `توريل` | 13 | Geographic Area Tab |
| `قناة السويس` | 12 | Geographic Area Tab |
| `جديلة` | 11 | Geographic Area Tab |
| `طلخا` | 11 | Geographic Area Tab |
| `المشاية` | 11 | Geographic Area Tab |
| `حي الجامعة` | 10 | Geographic Area Tab |
| `مناطق أخرى` | 59 | Geographic Area Tab |

---

## 4. Address Normalization Stats & Unmapped Locations

- **Governorate (`city`):** `Dakahlia` (302 / 302 rows — 100% matched verbatim to `egypt-locations.json`)
- **Districts (`address_district`):** `El Mansora 1`: 173, `E Mansora 2`: 114, `Talkha`: 13, `El Mansora`: 2 (100% matched verbatim)
- **Catalog Areas (`address_area`):** `35` rows matched verbatim (`Talkha`, `Gedila`, `Sandoub wa Kafr Al-Manasra`, `Mit Khamis wa Kafr El-Mogi`, `Qism Than El-Hiwar`); `267` rows left blank because `egypt-locations.json` lists historical administrative shiyakhas rather than modern Mansoura neighborhoods.

### Unmapped Localities (Preserved cleanly in `address_street`, `address`, and `custom__neighborhood`)

| Parent District (`address_district`) | Local Neighborhood | Row Count |
|---|---|---|
| `El Mansora 1` | تقسيم خطاب | 33 |
| `El Mansora 1` | تقسيم الزعفران | 25 |
| `E Mansora 2` | تقسيم أبو الليل | 24 |
| `El Mansora 1` | شارع الجلاء | 18 |
| `E Mansora 2` | حي الأشجار | 17 |
| `El Mansora 1` | أحمد ماهر | 16 |
| `El Mansora 1` | عبد السلام عارف | 15 |
| `E Mansora 2` | مدينة مبارك | 14 |
| `E Mansora 2` | توريل | 13 |
| `El Mansora 1` | سامية الجمل | 13 |
| `El Mansora 1` | حي الجامعة | 10 |
| `El Mansora 1` | المشاية | 8 |
| `E Mansora 2` | الدراسات | 6 |
| `E Mansora 2` | شارع الجيش | 4 |
| `E Mansora 2` | قناة السويس | 4 |
| `El Mansora 1` | شارع البحر | 4 |
| `E Mansora 2` | الأمن المركزي | 3 |
| `E Mansora 2` | خالد بن الوليد | 3 |
| `E Mansora 2` | شارع المطافي | 3 |
| `El Mansora 1` | أولاد طه | 3 |
| `El Mansora 1` | الترعة | 3 |
| `El Mansora 1` | شارع النخلة | 3 |
| `El Mansora 1` | شارع محمد فتحي | 3 |
| `E Mansora 2` | جامعة السلاب | 2 |
| `E Mansora 2` | شارع طه حسين | 2 |
| `El Mansora 1` | شارع الجمهورية | 2 |
| `E Mansora 2` | تقسيم طابا | 1 |
| `E Mansora 2` | شارع الأتوبيس القديم | 1 |
| `E Mansora 2` | شارع المختلط | 1 |
| `E Mansora 2` | شارع باتا | 1 |
| `E Mansora 2` | شارع سعد الشربيني | 1 |
| `E Mansora 2` | مجمع البر والوفاء | 1 |
| `E Mansora 2` | مجمع المحاكم | 1 |
| `E Mansora 2` | منطقة مدرسة الصفوة | 1 |
| `El Mansora 1` | ابن زيد | 1 |
| `El Mansora 1` | السكة الجديدة | 1 |
| `El Mansora 1` | الشيخ حسانين | 1 |
| `El Mansora 1` | شارع بنك مصر | 1 |
| `El Mansora 1` | شارع جيهان | 1 |
| `El Mansora 1` | شارع حسين بك | 1 |
| `El Mansora 1` | شارع معاذ بن جبل | 1 |
| `El Mansora 1` | شارع منتصر | 1 |

---

## 5. Draft Rows, Price/Data Flags & Near-Duplicates

| Legacy ID | Flag Type | Details |
|---|---|---|
| `ROW-056` | Missing Price -> Draft | السعر مفقود؛ ضُبطت status=draft, ai_enabled=false |
| `ROW-059` | Missing Area | المساحة مفقودة في الملف الأصلي؛ تُرك حقل area فارغاً |
| `ROW-065` | Suspect Price -> Draft | السعر (2048) يبدو مسجلاً بالآلاف (16 ألف/متر) بدون تأكيد صريح في النص؛ وُضع كمسودة |
| `ROW-066` | Suspect Price -> Draft | السعر (1536) يبدو مسجلاً بالآلاف (16 ألف/متر) بدون تأكيد صريح في النص؛ وُضع كمسودة |
| `ROW-074` | Missing Owner Phone | رقم المالك مفقود في البيانات الأصلية |
| `ROW-077` | Rent/Sale Conflict -> Draft | مصنف إيجار بسعر 3,200,000 جنيه (يبدو سعر بيع)؛ وُضع كمسودة لحين التأكيد |
| `ROW-093` | Missing Owner Phone | رقم المالك مفقود في البيانات الأصلية |
| `ROW-094` | Missing Owner Phone | رقم المالك مفقود في البيانات الأصلية |
| `ROW-104` | Suspect Price Outlier -> Draft | سعر 28,980,000 لشقة 126م (230 ألف/متر — صفر زائد محتمل على 2,898,000)؛ وُضع كمسودة |
| `ROW-111` | Missing Area | المساحة مفقودة في الملف الأصلي؛ تُرك حقل area فارغاً |
| `ROW-157` | Price Corrected from Row Text | السعر المسجل 1,000,000 صُحّح إلى 10,000,000 بناءً على النص الصريح "المطلوب: 10 مليون جنيه نهائي" |
| `ROW-243` | Missing Price -> Draft | السعر مفقود؛ ضُبطت status=draft, ai_enabled=false |
| `ROW-271` | Area Corrected (Sold Unit) | المساحة 12م كانت خطأ استخراج من عرض الشارع؛ صُحّحت إلى 145م (صافي 125م) من نص الإعلان، والوحدة مصنفة sold |
| `ROW-271` | Sold Unit -> Draft & AI Off | الوحدة مسجلة "تم بيعها"؛ ضُبطت availability=sold, status=draft, ai_enabled=false |
| `ROW-272` | Area Corrected (Sold Unit) | المساحة 12م كانت خطأ استخراج من عرض الشارع؛ صُحّحت إلى 145م (صافي 125م) من نص الإعلان، والوحدة مصنفة sold |
| `ROW-272` | Sold Unit -> Draft & AI Off | الوحدة مسجلة "تم بيعها"؛ ضُبطت availability=sold, status=draft, ai_enabled=false |
| `ROW-273` | Area Corrected (Sold Unit) | المساحة 12م كانت خطأ استخراج من عرض الشارع؛ صُحّحت إلى 145م (صافي 125م) من نص الإعلان، والوحدة مصنفة sold |
| `ROW-273` | Sold Unit -> Draft & AI Off | الوحدة مسجلة "تم بيعها"؛ ضُبطت availability=sold, status=draft, ai_enabled=false |
| `ROW-276` | Sold Unit -> Draft & AI Off | الوحدة مسجلة "تم بيعها"؛ ضُبطت availability=sold, status=draft, ai_enabled=false |
| `ROW-277` | Sold Unit -> Draft & AI Off | الوحدة مسجلة "تم بيعها"؛ ضُبطت availability=sold, status=draft, ai_enabled=false |

### Near-Duplicate Pair Flagged for Manual Review (Not Auto-Merged)
- `ROW-047` (`بيت 150م - طلخا`, تقسيم المعلمين, `6,000,000 EGP`, phone `01070329006`) vs `ROW-060` (`بيت 150م - طلخا`, تقسيم المعلمين, `18,000,000 EGP`, phone `01090805315`): Identical architectural description but different listed prices and contacts — kept separate for broker verification.

---

## 6. Saved Dashboard Template Specification (`لوحة التحكم والبحث`)
- **KPI Cards:** Total Units (unit-level rows), Available for Sale, Average Sale Price/m² (`price_per_meter > 1000`), Repeat-Owner Units.
- **Market Summary Table (16 Geographic Inventories):** Columns = `المنطقة`, `إجمالي الوحدات`, `متاح (بيع)`, `إيجار / أخرى`, `متوسط المساحة (م²)`, `متوسط السعر (ج)`, `متوسط المتر (ج)`, `نسبة المعروض` + Totals Row.
- **Multi-Criteria Quick Search:** Filters on `المنطقة`, `النوع`, `الحالة`, `أقصى سعر (ج)` returning `العنوان`, `النوع`, `المنطقة`, `المساحة`, `السعر`, `سعر المتر`, `الدور`, `رقم المالك`.