# SEHA APP SYSTEM — سجل التقدم

> **ملاحظة دائمة:** أي تعديل جاي يحتاج حاجات جديدة في قاعدة البيانات بناءً على متطلبات جديدة،
> يجب الموافقة أولاً قبل تنفيذه. بعد الموافقة يُطبَّق بـ migration جديدة فقط — لا حذف للبيانات الموجودة ولا تعديل في migrations القديمة.

---

## الجلسة الأولى — بناء القاعدة (قبل 2026-12-04)

### ما اتبنى
- هيكل Django الكامل: `seha_project/` بـ app واحدة `apps/core`
- قاعدة بيانات PostgreSQL: `seha_db` على localhost:5432
- نظام المصادقة المخصص (`AbstractBaseUser`) بإيميل بدل username

### الجداول المنشأة (migration 0001_initial)
| الجدول | الوصف |
|--------|-------|
| `users` | المستخدمون — email, full_name, role, company_scope, failed_attempts, locked_until, must_change_password |
| `companies` | الشركات — code, name_ar, name_en, has_inventory, fiscal_year_start |
| `roles` | الأدوار |
| `role_permissions` | صلاحيات كل دور لكل صفحة |

### الملفات المنشأة
- `apps/core/models.py` — User, Company, Role, RolePermission, UserManager
- `apps/core/views.py` — login_view, logout_view, modules_home, dashboard
- `apps/core/middleware.py` — AuthMiddleware, AuditMiddleware
- `apps/core/urls.py` + `apps/core/urls_settings.py`
- `seha/settings.py` — `MAX_LOGIN_ATTEMPTS = 5`, `AUTH_USER_MODEL = 'core.User'`
- Templates: login.html, modules.html, dashboard.html
- Templates/settings: users.html, roles.html, companies.html, warehouses.html, user_form.html, role_form.html

---

## الجلسة الثانية — 2026-12-04

### ما اتعمل

#### 1. صفحة المستخدمين — شريط الفلترة
- **تعديل:** `templates/core/settings/users.html`
- وُضعت الحقول الأربعة في صف واحد: بالاسم أو الإيميل + كل الأدوار + نطاق الشركة + الحالة
- أزرار الإجراءات (استيراد / تصدير / إضافة) في نهاية الصف يمين المستخدم (`margin-left:auto` بدل `margin-right:auto` بسبب RTL)
- **مشكلة حُلّت:** عناصر select كانت تنضغط لـ 21px — الحل `flex-shrink:0; width:auto`

#### 2. زر التصدير — Excel
- **ملف جديد:** view `users_export` في `apps/core/views_settings.py`
- يُصدّر المستخدمين المفلترين (نفس فلاتر صفحة القائمة) كملف xlsx
- الملف RTL، header أخضر غامق (#0f2318)، أعمدة: الاسم الكامل، الإيميل، الموبايل، الوظيفة، الدور، الشركة، الحالة، آخر دخول
- يستخدم مكتبة `openpyxl 3.1.5` (موجودة في requirements.txt)
- URL: `GET /settings/users/export/` ← `name='users_export'`

#### 3. زر الاستيراد — Excel/CSV
- **ملف جديد:** view `users_import` في `apps/core/views_settings.py`
- يقبل xlsx / xls / csv
- أعمدة عربية وإنجليزية مقبولة (aliases)
- يُنشئ المستخدمين بباسوردات مؤقتة، يتخطى الإيميلات الموجودة
- يرجع JSON: `{ok, created: [{name, email, password}], skipped, errors}`
- URL: `POST /settings/users/import/` ← `name='users_import'`
- Modal في الصفحة: drag-and-drop zone، جدول بالنتائج والباسوردات، زر "نسخ كل الباسوردات"

#### 4. زر ريست الباسورد
- **ملف معدّل:** view `user_reset_password` في `apps/core/views_settings.py`
- يولّد باسورد مؤقت 12 حرف، يُعيّن `must_change_password=True`، يفكّ قفل الحساب
- URL: `POST /settings/users/<pk>/reset-pass/` ← `name='user_reset_password'`
- Modal في الصفحة: يعرض الباسورد الجديد مرة واحدة مع زر نسخ

#### 5. بطاقة الدخول (PDF من المتصفح)
- **تعديل:** `templates/core/settings/users.html` — زر "تحميل بطاقة الدخول" في modal الريست
- دالة `printCard()` في JavaScript: تُنشئ ملف HTML بشعار SEHA وبيانات الدخول
- الملف يُحمَّل مباشرة (`Blob + a.download`) بدون popup
- المستخدم يفتحه في المتصفح ← تفتح نافذة الطباعة تلقائياً ← يحفظ PDF ويبعته واتساب

#### 6. تحسين `generate_temp_password`
- **ملف معدّل:** `apps/core/models.py`
- قبل: عشوائي بالكامل — ممكن يطلع كله حروف
- بعد: يضمن على الأقل حرف كبير + حرف صغير + رقم + رمز من `!@#$`
- اختُبر 10 باسوردات متتالية — كلها PASS

#### 7. فرض تغيير الباسورد المؤقت
- **ملف معدّل:** `apps/core/views.py` — `login_view` تُحوّل لـ `/change-password/` إذا `must_change_password=True`
- **ملف معدّل:** `apps/core/middleware.py` — `AuthMiddleware` تمنع الوصول لأي صفحة حتى يُغيَّر الباسورد
- **ملف جديد:** `templates/core/change_password.html` — صفحة تغيير الباسورد بنفس ديزاين صفحة الدخول
- **view جديد:** `change_password` في `apps/core/views.py`
- URL: `/change-password/` ← `name='change_password'`

#### 8. إصلاح bug — صفحة الشركات
- **ملف معدّل:** `templates/core/settings/companies.html`
- `syncTypeStyle()` كانت تُشغَّل في صفحة القائمة حيث `type-inv` غير موجود → `TypeError`
- الحل: null guard `if (!invEl) return;`

#### 9. إصلاح bug — Modal خارج content block
- **ملف معدّل:** `templates/core/settings/users.html`
- Modal الريست والاستيراد كانا مكتوبَيْن بعد `{% endblock %}` فلم يُعرضا
- الحل: نقلهما داخل الـ content block

---

## URLs المضافة (`apps/core/urls_settings.py`)

```
GET  /settings/users/export/           → users_export
POST /settings/users/import/           → users_import
POST /settings/users/<pk>/reset-pass/  → user_reset_password
GET  /change-password/                 → change_password  (في urls.py)
```

---

## الحالة الحالية

### مُعتمد وشغّال ✅
- تسجيل الدخول / الخروج
- قفل الحساب بعد 5 محاولات خاطئة (15 دقيقة)
- إجبار تغيير الباسورد المؤقت عند أول دخول
- CRUD كامل: المستخدمون، الأدوار، الشركات، المخازن
- تصدير المستخدمين Excel
- استيراد المستخدمين من Excel/CSV
- ريست الباسورد مع modal وبطاقة الدخول PDF

### غير مُعتمد / مقترح ⏳
- إرسال بيانات الدخول بالإيميل (SMTP Gmail) **(مقترح)**
- إرسال واتساب تلقائي عبر WhatsApp Business API **(مقترح)**
- صفحة "نسيت كلمة المرور؟" (الرابط موجود في صفحة الدخول لكن يؤدي لـ `#`) **(مقترح)**
- Audit log حقيقي (AuditMiddleware موجودة لكن فارغة)
- ربط Zoho والمزامنة (رابط في الشريط الجانبي لكن لا view)
- باقي الموديولات: المخازن، التسعير، المشتريات، الحسابات، التقارير

---

## مشاكل معروفة
- جدول `otp_totp_totpdevice` غير موجود في DB — يمنع حذف مستخدم من Django shell (CASCADE). لا يؤثر على التشغيل العادي.
- المستخدم الذي انتهت صلاحيته (`locked_until` مضت) يظل `failed_attempts=5` حتى يسجّل دخولاً ناجحاً — سلوك مقصود.

---

## بيانات الاتصال (للتطوير فقط)
- **DB:** PostgreSQL — `seha_db` @ localhost:5432 — user: `postgres`
- **Admin:** `admin@sehaapp.com` / `Admin@1234`
- **تشغيل السيرفر:** `python manage.py runserver` من `D:\ap ses\seha_project\`
