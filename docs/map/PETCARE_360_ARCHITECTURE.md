# PetCare 360 | 3D Map Architecture & Codex Playbook

**Version 1.0 · 17 December 2026 · Pakistan · Planning document**

**Implementation update · 17 December 2026** — [Phase 6 report and rollback](PHASE_6_REPORT.md). Local checks aur launch se pehle baqi live verification is report mein hain. Neeche original audit baseline aur reusable prompts preserve hain.

**Phase 7 · Map and discovery** — [Implementation, tests and limits](PHASE_7_REPORT.md). Map/List switching, mobile sheet, viewport search, category pins aur clustering implement ho gaye hain.

**Phase 8 · Business directory** — [Branch management, filters and migration](PHASE_8_REPORT.md). Har existing place apni ID ke saath branch rahega. Business grouping, parent categories aur service ke mutabiq animal filters add kiye gaye hain. Database revision `0004_business_directory` required hai.

**Phase 9 · Pet owner accounts** — [Dashboard, access rules and rollout](PHASE_9_REPORT.md). Owner registration, private pet profiles, favorites aur map preferences revision `0005_pet_owner_accounts` mein add ho gaye hain. Guest search aur admin accounts independent hain.

**Phase 10 · Business portal and moderation** — [Workflow, evidence, tests and rollback](PHASE_10_REPORT.md). Registration, branch claims, staff access, private evidence review, corrections, publication aur suspension revision `0006_provider_reviews` mein add ho gaye hain.

**Phase 11 · Hours and emergency search** — [Availability rules, tests and rollback](PHASE_11_REPORT.md). Weekly shifts, special dates, closures aur emergency confirmation revision `0007_branch_availability` mein add ho gayi hain. Guest search `/emergency` par hai.

**Phase 12 · Appointments and clinic integration** — [Booking modes, adapter contract, tests and rollback](PHASE_12_REPORT.md). Internal slots aur owner appointments revision `0008_appointments` mein add ho gaye hain. Connected bookings ki confirmation clinic se aati hai. Integration synthetic adapter se test hui hai.

**Phase 13 · Visit reviews and reputation** — [Eligibility, ratings, moderation and rollback](PHASE_13_REPORT.md). Completed appointments ke liye reviews, branch replies, reports aur appeals revision `0009_visit_reviews` mein add ho gaye hain. Public rating mein eligible aur visible reviews shamil hain.

**Phase 14 · Analytics and sandbox plans** — [Counting rules, entitlements, tests and rollback](PHASE_14_REPORT.md). Business aur branch reports, sandbox Plus aur optional Sponsored card revision `0010_business_metrics` mein add ho gaye hain. Sponsored placements default mein band hain.

**Phase 15 · Multilingual search and community** — [Search evaluation, moderation, privacy and rollback](PHASE_15_REPORT.md). English, Urdu aur Roman Urdu filters aur optional Lost & Found board revision `0011_pet_notices` mein add ho gaye hain. Alerts local hain. AI aur board default mein band hain.

**Phase 16 · Advanced 3D and mobile** — [Map performance, verified arrivals, offline handling and rollback](PHASE_16_REPORT.md). Verified building outline, entrance aur parking guidance, reduced motion aur mobile fallbacks implement ho gaye hain. Latest revision `0012_arrival_guides` hai.

**Faisla** — Pehle ek city mein reliable discovery launch karein. Pet owner ko bina login nearby verified service, sahi contact aur directions milni chahiye. Phir branches, owner self-service, emergency availability aur booking ko expand karein.

| Agar aap… | Yahan se shuru karein |
|---|---|
| Product ka scope samajhna chahte hain | [A · Architecture aur current state](#part-a) |
| Screens, roles aur features plan kar rahe hain | [B · Experience aur pages](#part-b) |
| Database, integrations aur safety decide kar rahe hain | [C · Technical design](#part-c) |
| Priorities aur milestones set kar rahe hain | [D · Delivery plan](#part-d) |
| Codex se kaam karwana chahte hain | [E · Copy-ready prompts with solutions](#part-e) |

**Status ka matlab** — Existing = inspected implementation. Audit = dated evidence. Proposed = design recommendation. Future = demand, budget aur available data ke mutabiq optional. Is file ka koi prompt save hone se execute nahi hota.

<a id="part-a"></a>

## A · Architecture aur current state

### A1. Aaj project kya karta hai

[README](../../README.md), [audit](AUDIT_REPORT.md), [models](../../app/models.py), [API](../../app/api.py), [search service](../../app/services/places.py) aur [public map](../../app/static/js/find_care.js) baseline hain. Repository change ho sakti hai. Har implementation phase mein current files verify karein.

| Area | Existing baseline | Proposed improvement |
|---|---|---|
| Map | MapLibre GL JS, configurable style, MapTiler, 2D aur optional 3D tilt/buildings | Clusters, layers, selection highlight, graceful list fallback |
| Location | Browser GPS, map pin, Pakistan area search via server-side geocoder | Search this area, city fallback, bilingual suggestions |
| Nearby | 5, 10, 20 km, category, active/public rules, distance sorting | Services, species, open now, route time, spatial indexing when needed |
| Directory | Admin-managed Place aur PlaceType, public detail HTML | Business, branches, staff, services, photos, prices |
| Contact | Phone, WhatsApp, external directions aur booking links where configured | Inquiry tracking and optional booking integration |
| Timing | Free-text opening hours | Structured weekly hours, exceptions, availability freshness |
| Accounts | Admin sign-in, session and form protection | Pet owner, provider memberships, moderator, admin |
| Operations | Database geocoder cache and rate limiter | Monitoring, backups, verification history, abuse reporting |
| Future | Native booking, verified reviews, subscriptions aur AI proposed hain | Demand ke mutabiq phased rollout |

**Current public contract** — `/find-care` aur `/places/<place_id>` public pages hain. `/api/place-types`, `/api/geocode` aur `/api/places/nearby` public data dete hain. Admin aur login `/admin` ke andar hain. Purane links, filters aur IDs ke liye compatibility tests rakhein.

### A2. Target system

```text
  Guest / Pet owner       Business team             Moderator / Admin
          |                     |                           |
     Public web/PWA       Business portal             Admin console
          |                     |                           |
          +---------------------+---------------------------+
                                |
                    Flask application + API
                                |
   +---------------+------------+------------+------------------+
   |               |            |            |                  |
 Discovery     Directory     Identity     Booking        Trust & operations
 Search        Businesses    Roles        Slots          Verification
 Ranking       Branches      Memberships  Requests       Moderation
 Map filters   Services      Pet profiles Reminders      Reports, analytics
   |               |            |            |                  |
   +---------------+------------+------------+------------------+
                                |
               PostgreSQL  /  optional PostGIS
                 |                 |                 |
           Media storage    Cache / job queue   Integration adapters
                                                   |       |       |
                                               Geocoder  Clinic  Messaging
                                               Routing   system  Email/SMS

  Browser MapLibre ----------------------------------> Map style / tiles
  Browser GPS ---- explicit user choice -------------> Selected origin
```

**Architecture decision** — Flask modular monolith maintain karein. Ek deployable application mein discovery, directory, accounts, booking aur moderation ke separate modules hon. Module apne data rules ka owner ho. Abhi har module ke liye separate server, microservices ya frontend rewrite ki zaroorat nahi.

### A3. Chaar product boundaries

| Product | Audience | Responsibility |
|---|---|---|
| PetCare Map | Guests and pet owners | Explore, search, compare, emergency contacts, directions |
| PetCare Business | Business owners and staff | Listings, branches, staff, schedules, inquiries, analytics |
| PetCare Clinic | Connected clinic teams | Patient records, prescriptions, billing, inventory, clinic appointments |
| PetCare Admin | Platform team | Approval, disputes, moderation, settings, platform health |

Map standalone rahe. Clinic integration optional ho. Pehle Map aur Admin existing app mein evolve hon. Business portal isi application ka role-restricted area ho sakta hai. Clinic application ki apni release aur private database rahe.

<a id="part-b"></a>

## B · Experience aur pages

### B1. Core journeys

1. **Pet owner** — Area, GPS ya pin → animal/service select → nearby list aur map → details → call, directions, WhatsApp ya booking.
2. **Emergency visitor** — Emergency → location → optional species → recently confirmed suitable providers → one-tap call → alternatives aur directions. Login aur ads is flow se bahar rahen.
3. **Provider** — Existing branch search → claim ya register → proof submit → correction/approval → publish → hours aur contacts update.
4. **Moderator** — Pending queue → duplicate aur evidence review → decision with reason → audit log → dispute resolution.
5. **Connected clinic** — Publish permitted service information → return availability → receive request → confirm/cancel → send status back.

### B2. Roles aur permissions

| Capability | Guest | Pet owner | Business team | Moderator | Super admin |
|---|---|---|---|---|---|
| Map, details, contact, emergency | Yes | Yes | Yes | Yes | Yes |
| Pets, saved places, own bookings, reviews | — | Own | With owner role | — | Support by policy |
| Edit listing, pricing, team | — | — | Assigned scope | — | Audited support |
| Manage booking requests | — | Own request | Assigned branch | — | Escalations |
| Review claims, reports, verification | — | Report | Submit/respond | Assigned queue | Yes |
| Global settings, roles, categories | — | — | — | — | Yes |

Ek account multiple roles rakh sakta hai. Har request par server user, action aur target branch check kare. Moderator apni listing approve na kar sake. Private records tak access purpose aur audit ke saath limited ho.

### B3. Sitemap

```text
PUBLIC
  Home / Explore 3D Map
    Location search, GPS, pin, filters, map/list, radius, layers, route
  Service directory
    City > category > services > results
  Business / branch profile
    Overview, verification date, services & prices, doctors, photos
    Hours, reviews, contact, emergency availability, directions, booking
  Emergency | Lost & Found | Register / Claim business
  Login / Register | Help | Report incorrect information

PET OWNER
  Overview | My pets (species, breed, preferences)
  Appointments | Saved places | Recently viewed | My reviews
  Notifications | Complaints | Account & privacy settings

BUSINESS PORTAL
  Overview & statistics | Business profile | Branch management
  Map pin & entrance | Services & pricing | Staff / doctors
  Weekly & special hours | Emergency availability | Calendar
  Gallery | Inquiries | Review responses | Verification
  Subscription | Staff access | Settings

ADMIN CONSOLE
  Overview (businesses, active users, approvals, bookings, map activity)
  Businesses & branches | Categories | Users & memberships
  Verification center | Map quality | Booking disputes
  Reviews | Reports & complaints | Ads | Revenue analytics
  Notifications | Audit logs | System settings
```

### B4. Map interface

**Desktop proposal**

```text
+------------------------------------------------------------------------+
| PetCare 360     Explore   Services   Emergency      Saved     Sign in    |
+--------------------------+---------------------------------------------+
| Find care nearby         | [2D / 3D]  [Layers]      [Search this area]  |
| [Search area or service] |                                             |
| Use my location          |         Clinic A                Pharmacy     |
| Clinics  Stores  More    |                          +                  |
| Animal  Open now  24/7   |               You                           |
| Radius  5 / 10 / 20 km   |                                             |
|--------------------------|         +---------------------------+       |
| Nearby places            |         | Selected clinic           |   +   |
| Clinic A     1.2 km      |         | Hours and verification    |   -   |
| Open until 10 pm         |         | Call  Directions  Book    |  GPS  |
| Clinic B     2.0 km      |         +---------------------------+       |
+--------------------------+---------------------------------------------+
```

**Mobile proposal**

```text
+--------------------------------+
| PetCare 360     Emergency   ☰  |
| Search area or service         |
| Clinics   Stores   Filters     |
| [2D/3D]                 Layers |
|         A          B           |
|             You            GPS |
|                            +/- |
+----------- handle -------------+
| Nearby places       List view  |
| Selected clinic      1.2 km    |
| Hours / last confirmation      |
| Call      Directions      Book |
+--------------------------------+
| Map    Saved    Bookings    Me |
+--------------------------------+
```

Mobile bottom sheet collapsed, half aur full states support kare. Drag ke saath accessible expand/collapse buttons hon. Selected card aur marker sync hon. Back se search context restore ho. Sample names, distances aur hours illustration hain. Live interface actual records se populate ho.

**Visual direction** — Existing teal, white aur dark text identity continue karein. Category ke liye icon + text, status ke liye label + color, keyboard focus, readable contrast, reduced motion aur Urdu RTL layout test karein. Weak device par 2D default rahe.

### B5. Map engine priorities

| Priority | Features | Acceptance |
|---|---|---|
| Essential | Category markers, cluster counts, preview, list toggle, Search this area, location reset | Marker aur card same branch select karein. Moving map khud se repeated searches na bheje |
| Essential after structured data | Open now, 24/7, emergency, species, service filters | Missing data ko Unknown dikhayein. Emergency status alag rahe |
| Next | Route preview, travel time, selected building, fullscreen, dark mode | Straight-line km aur road ETA alag labels. Unsupported layers gracefully hide hon |
| Optional | Satellite, camera animation, coverage heatmaps, street imagery | Provider rights, performance aur data availability check hon |
| Advanced | Custom 3D pins, entrance photos, parking, 360° tours, hospital floors | Verified assets aur matching building data ke baghair exact building highlight na karein |

### B6. Categories, services aur animals

| Category | Examples |
|---|---|
| Healthcare | Veterinary clinic, hospital, emergency care, pharmacy, lab, vaccination |
| Shopping | Pet food, toys, medicine, supplies, accessories |
| Lifestyle | Grooming, training, walking, sitting, spa |
| Accommodation & transport | Boarding, daycare, pet hotel, transport |
| Community | Rescue, shelters, adoption, NGOs, lost and found |

Animal filters mein dogs, cats, birds, rabbits, fish, horses, livestock aur exotic animals include ho sakte hain. Ek branch multiple services offer kare. Species support service level par record karein. Misal ke taur par grooming dogs ke liye ho sakti hai jabke consultation cats aur birds ke liye bhi ho.

<a id="part-c"></a>

## C · Technical design

### C1. Recommended stack aur scaling decisions

| Layer | Recommendation | Kab expand karein |
|---|---|---|
| Web | Flask, Jinja, HTML, CSS, JavaScript | Responsive flows stable hone ke baad installable PWA |
| API & data | Flask blueprints, SQLAlchemy, Alembic | External consumers ke liye versioned API contract |
| Database | SQLite local, PostgreSQL production target | Representative data par profiling ke baad PostGIS |
| Maps | MapLibre GL JS + configurable style/tiles | Optional 3D, satellite, dark style with correct attribution |
| Area search | Existing server-side geocoder, Pakistan scope, cache, shared DB limiter | Provider-supported autocomplete ya curated local area index |
| Routing | External directions initially, later routing API or OSRM | Road ETA and route preview ki demand par |
| Cache & jobs | Existing DB cache and rate limiter | Measured contention par Redis, reminders/imports ke liye RQ ya Celery |
| Media | Object storage, thumbnails, private verification documents | Public images ke liye CDN when traffic justifies it |
| Communication | Email, WhatsApp, SMS, push via adapters | Consent, retries, delivery tracking aur opt-out ke saath |
| Operations | Structured logs, error tracking, backups, restore drills | Slow query analysis, alerts, provider cost dashboards |

**Current search path** — SQL bounding box → active/public place aur active type → Python Haversine distance → radius check → distance and ID order → pagination. Current limit maximum 100 results per request hai. Straight-line distance ko drive time samajhna galat hoga.

**Scale path** — Candidate count, query latency, memory aur p95 ko realistic city datasets par measure karein. Zaroorat par PostGIS geography point, GiST index aur distance filter evaluate karein. Units, coordinate order, radius edges aur stable pagination ki parity tests hon. Viewport search ke bounds aur result count cap karein. Sirf loaded page ko total marker population assume na karein.

### C2. Data model

**Key decision** — Business ek brand ya organization hai. Branch ek physical location hai. Example mein ek business ki Lahore mein teen aur Islamabad mein do branches ho sakti hain. Har branch ka pin, phone, schedule aur service set independent ho.

```text
User 1 ----- * Membership * ----- 1 Business 1 ----- * Branch
 |                 |                     |               |
 |           branch scope                |               +-- Location / entrances
 |                                 Claims / proof        +-- Hours / exceptions
 +-- Pet profiles                                        +-- Staff assignments
 +-- Favorites -----------------------> Branch           +-- Photos / contacts
 +-- Review --------------------------> Branch           +-- Availability events
 +-- Appointment ---------------------> Branch service   |
          |                                      |       |
          +-- Status history              Service *-- BranchService
          +-- Slot / external reference              |
                                               Supported species
```

| Domain | Proposed entities | Core rule |
|---|---|---|
| Identity | Users, Roles, Permissions, Memberships | Membership business aur optional branch scope define kare |
| Directory | Businesses, Branches, BusinessClaims | Stable public ID, duplicate review, reversible visibility |
| Location | BranchLocations, Cities, Areas, Entrances | Valid coordinates, primary pin, correction history |
| Taxonomy | Categories, Services, BranchServices, AnimalTypes, ServiceSpecies | Many-to-many support, price/currency optional |
| Team | Staff, BranchAssignments, Schedules | Public staff information aur account permissions separate |
| Availability | WorkingHours, SpecialHours, AvailabilityEvents | Local timezone, overnight hours, expiry, last confirmation |
| Pet owner | PetProfiles, Favorites, Preferences | Minimum relevant data, owner-controlled access |
| Booking | Appointments, TimeSlots, AppointmentHistory | Capacity control, external reference, idempotent requests |
| Reputation | Reviews, Ratings, ReviewReports, Responses | Eligible interaction, moderation, transparent totals |
| Media & trust | Photos, Documents, VerificationRequests, ApprovalHistory | Private evidence, access logs, review expiry |
| Messaging | Notifications, Inquiries, DeliveryAttempts | Consent and duplicate prevention |
| Operations | AuditLogs, Reports, GeocoderCache, RateLimitBuckets | Retention policy, sensitive fields omitted |
| Commercial | Plans, Subscriptions, Payments, SponsoredPlacements | Paid status separate from verification and emergency order |

**Migration approach**

1. Existing AdminUser, Place, PlaceType, GeocoderCache aur RateLimitBucket ko inventory karein. Live migration history preserve karein.
2. Additive tables aur nullable references introduce karein. First iteration mein Place ko physical branch ke taur par reuse karna practical hai.
3. Har legacy place ko traceable business mapping dein. Sirf same name dekh kar branches merge na karein. Suspected duplicates review queue mein rakhein.
4. Original IDs, public URLs, listing visibility, category keys, phones, coordinates aur booking URLs preserve karein. Existing hours text rakhein jab tak structured data confirm na ho.
5. Counts, sample records, API parity aur rollback verify karein. Write path switch ke baad old fields tab retire karein jab readers migrate ho chuke hon.

### C3. Registration, claims aur trust

```text
Search existing listing
    +-- Found ------> Claim branch ------> Ownership review
    +-- New --------> Draft business ----> Branch, pin, services, proof
                                                  |
                                            Pending review
                             +--------------------+----------------+
                       Needs changes           Approved          Rejected
                             |                    |                 |
                        Resubmit          Publish if eligible   Reason / appeal
```

| Independent state | Values |
|---|---|
| Profile review | Draft, Pending, Needs changes, Approved, Rejected |
| Verification | Unverified, Pending, Verified, Expired, Revoked |
| Publication | Private, Published, Suspended, Closed |
| Current availability | Unknown, Available, Unavailable, Expired |

Publish decision mein valid location, active category, display policy aur moderation status check karein. Verification kis cheez ki hui hai aur kab hui hai ye explicitly dikhayein. Business ownership proof aur emergency capability alag cheezen hain. Suspension public search, detail aur cached listings par apply ho.

### C4. Emergency discovery

```text
Emergency → GPS / manual area / map pin → optional species
   → eligible branches → recently confirmed availability first
   → call now / directions / WhatsApp / share location by choice
   → show alternative numbers or offer a wider radius
```

- Contact information login ke baghair accessible ho. Emergency screen ad-free aur lightweight ho.
- Weekly schedule, emergency service capability aur current availability alag fields hon. 24/7 schedule alone live capacity prove nahi karta.
- Confirmation mein branch, service, supported species, source, confirmed time aur expiry record karein. Expired confirmation ko Unknown karein.
- No confirmed match par clear message aur separately labeled unconfirmed contacts dikhayein. Call karke availability confirm karne ki option dein.
- GPS permission deny ho to manual search. Routing unavailable ho to straight-line km label aur external directions. Map fail ho to usable list aur phone links.
- Exact user location sirf explicit share action par recipient ko bhejein. Availability freshness window pilot ke data se decide karein.

### C5. Search, ranking aur languages

Required service, species, public visibility aur selected strict filters pehle apply karein. Eligible results par optional relevance order test karein. Distance-only order user ke liye available rakhein.

| Ranking factor | Experimental weight |
|---|---:|
| Distance ya comparable travel time | 30% |
| Requested service fit | 25% |
| Availability | 20% |
| Verification | 10% |
| Rating with review count | 10% |
| Information freshness | 5% |
| **Total** | **100%** |

Scores normalize karein, missing values aur new businesses ke liye documented defaults rakhein. Same scores par distance phir stable ID. Paid placement organic score ko modify na kare. Emergency eligibility aur order separate hon.

Search examples — `Cat doctor near me`, `24 hour vet Lahore`, `German Shepherd grooming`, `Bird specialist Islamabad`, `Pet pharmacy open now`, `Mere qareeb billi ka doctor`, `لاہور میں بلی کا ڈاکٹر`.

Pehle multilingual aliases, spelling variants aur service/location parsing use karein. AI baad mein structured filters suggest kar sakta hai. Real listings, hours aur availability registry se aayen. User ko interpreted filters edit karne dein.

### C6. Clinic integration aur booking

```text
PETCARE MAP / BUSINESS           INTEGRATION            PETCARE CLINIC
Directory and map    <----- public service data -----   Doctors and schedules
Availability display <----- timestamped slots -------   Slot inventory
Booking request      ----- unique request ID ------->   Confirm or reject
Booking history      <----- status and event ID -----   Reschedule / cancel
                                                        Private patient data
                                                        stays in clinic system
```

| Data | Source of truth |
|---|---|
| Public pin, listing, discovery, reviews | Map platform |
| Public service and doctor summary | Approved business profile or agreed clinic feed |
| Connected clinic schedules and confirmed bookings | Clinic system |
| Standalone booking if enabled | Map booking module |
| Patient medical history, prescriptions, inventory, billing | Clinic system only |

Connected branch ke liye secure API contract, scoped integration identity, external IDs, authenticated events aur retry-safe delivery design karein. Duplicate, late aur out-of-order updates handle hon. Disconnection par Pending ya Unknown state aur reconciliation job ho.

**Branch booking modes** — Contact only, external link, internal booking, connected clinic. Ek branch ka active mode explicit ho. External link click ko confirmed appointment count na karein.

**Appointment lifecycle** — Requested → Pending → Confirmed / Declined / Expired. Confirmed → Completed / Cancelled / No-show. Rescheduling mein slot changes atomically validate hon. Same slot ki concurrent requests par capacity exceed na ho.

### C7. Reliability, privacy aur operational readiness

| Risk | Proposed response | Verification |
|---|---|---|
| Production fallback secret | Explicit environment policy, missing/placeholder production secret par startup fail | Production startup tests, local dev still works |
| Index mismatch | Alembic aur metadata align, existing unique constraints preserve | Migration cycle, schema check, duplicate rejection |
| Weak reproducibility | Tested dependency constraints, repeatable clean install | Fresh build and tests |
| Map/geocoder unavailable | Independent location paths, cache, list, friendly retry | Simulate timeout, unavailable WebGL, quota response |
| GPS exposure | Minimize precision and retention, review URLs, logs and analytics | Inspect requests and logs with synthetic coordinates |
| Cross-business access | Server-side scoped permissions and audit history | Two-business isolation tests |
| Listing abuse | Duplicate review, reports, suspension, private proof | Permission and public visibility tests |
| Data loss | Encrypted backups, restore drill, reversible rollout | Restore into isolated database and compare records |
| Provider configuration | Review key restrictions, attribution, usage limits, plan and contact settings before launch | Test configured provider on staging and simulate failures |

Operational checklist mein HTTPS, secure session cookies, debug off, CSRF, protected credentials, admin access logging aur monitored errors include hon. Logs mein passwords, tokens, exact GPS aur private documents avoid karein. Useful metrics mein provider errors, latency, pending reviews aur stale records hon.

<a id="part-d"></a>

## D · Delivery plan

### D1. Audit se immediate priorities

[16 December 2026 audit](AUDIT_REPORT.md) ka result **PASS WITH ISSUES** tha. Report mein SQLite Python 58 tests aur JavaScript 10 tests pass hue. PostgreSQL suite, migration parity aur real-provider browser validation us audit mein complete nahi hue. Ye historical results hain. Latest UI aur current code par fresh results separately record karein.

| Order | Action | Completion evidence |
|---|---|---|
| 1 | Production secret fallback fix | Missing, placeholder, valid secret and explicit development tests |
| 2 | Admin username aur place type key ke unique index definitions align | Both fields remain unique, no unexplained schema drift |
| 3 | SQLite aur isolated PostgreSQL migration and regression verification | Fresh and upgraded database results separately reported |
| 4 | Real browser public map, mobile controls, admin editing and provider failure | Screenshots or test evidence, mocked vs live clearly labeled |
| 5 | Dependency reproducibility, production configuration, backup restore | Repeatable build, launch checklist, restore evidence |
| 6 | Update stale phase docs | Historical notes preserved, current runbook accurate |

### D2. Milestones

| Phase | Scope | Exit condition |
|---|---|---|
| 1–5 | Existing registration, nearby API, map, detail, geocoder | Baseline reviewed, audit issues tracked |
| 6 | Production readiness | Secret and migration issues addressed, outstanding checks explicit |
| 7 | Map and discovery | Map/list parity, usable mobile and failure states |
| 8 | Business, branches, taxonomy | Legacy records preserved, pilot directory usable |
| 9 | Accounts, privacy, favorites | Owner data isolation and guest discovery |
| 10 | Business portal, claims and moderation | Reviewable owner changes and auditable decisions |
| 11 | Structured hours and emergency | Fresh status, expiry, contact fallback |
| 12 | Booking and clinic integration | Correct booking ownership and concurrency tests |
| 13 | Reviews and reputation | Eligibility, moderation and rating integrity |
| 14 | Analytics and monetization | Reliable metrics, paid placement separation |
| 15 | Multilingual discovery and community | Editable filters, privacy controls, abuse handling |
| 16 | Advanced 3D and mobile | Measured performance, optional layers, reliable fallback |

**Pilot scope** — One city, selected categories, manually checked listings, mobile search, directions, direct contact, correction reports. Phases 6–8 ke baad limited pilot evaluate karein. Self-service approval, emergency mode aur native booking apne exit checks ke baad release karein.

**Success measures** — Zero-result searches by area, time to first useful result, search-to-contact rate, incorrect pin reports, verified contact freshness, listing approval time, booking confirmation rate, provider failures aur mobile load time. Initial city baseline collect karke targets set karein. Call click successful consultation prove nahi karta.

### D3. Growth options

| Opportunity | Solution | Dependency |
|---|---|---|
| AI discovery assistant | Natural language → editable search filters → real records | Multilingual taxonomy, evaluation set, no invented availability or diagnosis |
| Lost & Found | Missing/found photo, approximate area, opt-in alerts, protected contact, resolution | Moderation, reporting, retention and location privacy |
| Home visits | Mobile vets, home grooming, pickup/drop, service zones and travel fees | Coverage rules, appointment support, private address handling |
| Business analytics | Views, impressions, inquiries, phone/WhatsApp clicks, directions, bookings, feedback | Defined events and deduplication |
| Coverage planning | Aggregated demand and supply heatmaps | Minimum group sizes and location privacy |
| Rich 3D | Building highlights, entrance guidance, tours, parking and indoor maps | Verified geometry, asset rights and device performance |

### D4. Revenue model

| Option | Value |
|---|---|
| Free listing | Basic profile, accurate contact and map pin |
| Premium listing | Rich gallery, profile customization and business tools |
| Subscription | Calendar, analytics, team and multi-branch features |
| Sponsored listing | Clearly marked placement outside emergency results |
| Commission | Eligible completed bookings under agreed terms |
| Clinic integration | Optional connected management features |
| Enterprise | Multi-branch reporting and team controls |
| Partner API | Scoped access to approved public data |

Verification badge ownership aur evidence review se mile. Payment badge ya emergency priority purchase nahi kar sakta. Real charges, payment credentials aur customer notifications separate business approvals ke baad enable hon.

---

<a id="part-e"></a>

# E · Codex prompts with proposed solutions

**Requested session profile** — Codex · model label `Luna 5.6` · reasoning effort `High`. Ye user ki requested preference hai. Is environment mein exact model label ya availability verify nahi hui. Model aur effort client ke picker mein select hote hain. Prompt paste karne se session settings change nahi hotin.

### Istemaal ka tareeqa

1. Project root `D:\2\3d map` use karein. Agar workspace `D:\2` par hai to sirf `3d map` project target karein.
2. Sirf analysis ke liye **E0** copy karein. Is mode mein koi implementation nahi hogi.
3. Implementation ke liye **E1 master prompt + ek selected phase block** ek hi message mein paste karein. First recommended pair **E1 + P06** hai.
4. Har new session mein E1 dobara include karein. Completed phase ka evidence dekh kar next phase select karein. Remaining prompts backlog hain.
5. Agar sirf design chahiye to E0 ke end par phase number likhein. Planning aur implementation prompts ko mix na karein.

Prompts English mein hain taake repository identifiers aur test requirements precise rahen. User-facing summary Roman Urdu mein maangi gayi hai.

## E0 · Read-only architecture review

```text
Work only in D:\2\3d map. This is a READ-ONLY planning task.
Read docs/map/PETCARE_360_ARCHITECTURE.md, docs/map/AUDIT_REPORT.md,
README.md and the relevant current project files. Follow local instructions.
Do not edit files, generate code, install packages, run migrations, contact
providers, open secrets or write to any database. Inspect only what you need.

Compare the current implementation to the selected phase. If no phase was
specified, assess Phase 6. Distinguish repository evidence from proposals.
Return a short Roman Urdu report with findings by priority, file references,
proposed solution, dependencies, data flow, edge cases, acceptance tests,
migration and recovery strategy, and the smallest useful first change.
Explain any assumption that could change scope. Stop after the report.
```

## E1 · Master implementation prompt

```text
You are the implementation engineer for PetCare 360. Work only in the
standalone D:\2\3d map repository. Implement only the phase appended below.
If no phase is appended, provide a read-only plan and make no changes.

Start with applicable repository instructions, git status, README.md,
docs/map/PETCARE_360_ARCHITECTURE.md, docs/map/AUDIT_REPORT.md and relevant
code, migrations, tests and UI. Treat historical reports as evidence to verify.
Preserve existing user changes including untracked UI work. Keep Flask,
Jinja, SQLAlchemy, MapLibre and existing public contracts unless this phase
requires a documented compatible extension. Do not rewrite unrelated modules
or edit the separate clinic app. Use explicit ownership and server-side
authorization. Keep public search usable without login.

State the plan briefly, then implement the requested scope, tests and relevant
documentation. Prefer small reversible changes. Preserve data and URLs.
Use only isolated disposable test databases. Never run a destructive database
helper against an unverified target. Do not reset existing databases, reveal
secrets, send real notifications, charge money, deploy, push or commit.
Mock external dependencies unless live testing is explicitly authorized and
configured. Do not substitute a mock pass for live verification.

Run relevant regression tests and add focused tests for new behavior. Check
desktop and mobile layouts for UI work. If a prerequisite is unavailable,
complete independent work, explain the exact blocker and mark the affected
check BLOCKED or SKIPPED. Report actual results only. Do not start the next
phase. Finish with a Roman Urdu summary, changed files, solution, evidence,
remaining risks and rollback steps using the E2 format.
```

## P06 · Production readiness

**Problem** — Fallback secret aur metadata drift ki wajah se deployment confidence incomplete hai.

```text
Implement Phase 6 only. Reproduce current findings before changing them.
Inspect app/config.py, the application factory, app/models.py and migrations.
Define explicit development, testing and production secret handling. Reject
missing, blank or known placeholder production secrets without logging values.
Keep local development and isolated test setup predictable.

Inspect the actual uniqueness constraints and indexes on admin_users.username
and place_types.key. The original migration already declares UNIQUE constraints
plus ordinary indexes. Preserve uniqueness, choose a consistent metadata and
schema representation, and avoid redundant indexes. Preserve applied migration
history. Add a forward migration only if the deployed schema needs a change.

Test duplicate rejection, clean installation, upgrade from current head,
schema drift and reversible migration paths on disposable SQLite and, where
configured, PostgreSQL. Inspect scripts before running database helpers.
Run Python, JS and available browser tests. Check public and admin pages,
static asset delivery and provider failure. Document secure deployment settings,
tested dependency locking, remaining live checks and restore procedure.
Never report launch-ready while material verification is missing.
```

## P07 · Map and discovery

**Solution** — Single search state, synced map/list aur device-friendly fallback.

```text
Implement Phase 7 only. Preserve existing IDs, radius filters, URL behavior,
MapLibre setup and admin picker. Inspect find_care.html, the find_care JS
modules, current styles and API tests. Add accessible map/list switching,
category markers, clustering, a selected-place preview, explicit Search this
area, and a mobile results sheet with keyboard-accessible alternatives.
Keep 2D as default. Preserve 3D where compatible building data exists.

Define bounded viewport queries separately from radius queries. Make counts
and pagination honest. Handle stale responses, GPS denial, no matches, map
failure and unavailable geocoder. Keep list and contact actions usable.
Test selection synchronization, back navigation, race conditions, narrow
screens and desktop. Defer availability claims until Phase 11.
```

## P08 · Business and branch model

**Solution** — Place ko existing physical location samajh kar additive migration karein.

```text
Implement Phase 8 only. Introduce businesses and branch relationships while
preserving existing Place IDs, public URLs and visibility. Evaluate reusing
Place as the branch entity. Add categories, services and species associations
with branch-specific offerings. Keep existing place-type keys compatible.
Support branch-specific contacts, hours and map pins in admin and public views.

Provide an idempotent backfill strategy with count reconciliation. Do not
merge records solely by name. Queue suspected duplicates for human review.
Test pre-existing listings, inactive categories, multiple branches, multi-
service filtering, admin editing, missing coordinates and migration rollback.
Show a sample hierarchy using test fixtures only. No production seeding.
```

## P09 · Pet owner accounts and favorites

**Solution** — Guest discovery preserve karte hue private owner features add karein.

```text
Implement Phase 9 only. Build pet-owner registration, sign-in, sign-out,
private pet profiles, saved branches and preferences. Preserve admin access
and existing sessions safely. Define role and membership boundaries for later
business features. Use minimal personal fields, protected forms, appropriate
password handling and scoped server-side authorization.
Test guest map access, duplicate favorites, owner isolation, session expiry,
removed listings and access by an unrelated account. Do not collect clinical
records or persist precise search locations by default.
```

## P10 · Provider portal and moderation

**Solution** — Claim-first registration, separate approval states aur audit trail.

```text
Implement Phase 10 only. Add business registration, existing branch claims,
business and branch memberships, profile and service management, staff access
and a moderator queue. Separate verification, publication and availability.
Require evidence review, decision reasons, correction and resubmission.
Store verification evidence privately and restrict access. Prevent a reviewer
from approving their own business. Keep approved public data stable while
sensitive edits await review. Add report-incorrect-information and suspension.
Test duplicate claims, conflicting approvals, cross-branch edits, private
documents, publication rules, public detail visibility and audit history.
```

## P11 · Availability and emergency

**Solution** — Schedule aur live emergency confirmation ke separate rules.

```text
Implement Phase 11 only. Add structured weekly intervals, local time zone,
overnight schedules, special dates and closures. Preserve legacy hours text.
Expose Open, Closed and Unknown based on trusted data. Independently model
emergency capability, supported animals, confirmation source, timestamp
and expiry. Make freshness configurable and show when it was last confirmed.

Provide a guest-accessible, ad-free emergency view with manual area, GPS,
optional animal filters, direct call, directions, alternatives and an explicit
wider-radius action. Never infer current emergency capacity from hours alone.
Test overnight boundaries, holidays, stale confirmation, no eligible clinic,
denied GPS, provider outage and absence of sponsored ranking.
```

## P12 · Booking and clinic integration

**Solution** — Branch booking mode aur single authoritative schedule.

```text
Implement Phase 12 only. Preserve contact-only and external booking flows.
Add explicit internal and connected booking modes. Define availability,
appointment states, cancellation, rescheduling, history and retry-safe requests.
Prevent capacity conflicts with transactional controls and concurrency tests.

Create an adapter contract for a separate clinic system using test doubles.
For connected clinics let that system confirm appointments. Handle duplicate,
late and missing events, timeouts and reconciliation. Keep clinical records
outside this project. Do not invent live endpoints or credentials. Verify
that external clicks and pending requests never appear as confirmed visits.
Test cancellation, duplicate submission, slot contention and outage recovery.
```

## P13 · Reviews and reputation

**Solution** — Verified interaction aur transparent moderation rules.

```text
Implement Phase 13 only. Define review eligibility from a completed interaction,
one review per eligible interaction, ratings, edits, owner responses, reports,
moderator actions, appeal history and aggregate rating updates.
Use clear labels when evidence is limited. Protect reviewer privacy. Prevent
business staff from reviewing their own branch through privileged roles.
Test ineligible reviews, duplicates, hidden reviews, rating recalculation,
cross-business responses and unauthorized moderation.
```

## P14 · Analytics and revenue

**Solution** — Privacy-aware metrics aur clearly separated paid placements.

```text
Implement Phase 14 only. Define deduplicated business metrics for impressions,
profile views, call and WhatsApp clicks, directions, booking requests and
confirmed appointments. Scope dashboards by business and branch. Avoid exact
GPS, raw private search text and unnecessary user identifiers in events.
Add plan entitlements and clearly labeled sponsored placement behind a feature
flag. Use sandbox billing or mocks only. Keep verification and emergency
ordering independent of payments. Test event retries, tenant isolation,
expired subscriptions, empty reports and exclusion of ads from emergency.
```

## P15 · Multilingual search and community

**Solution** — Deterministic search aliases first, optional AI and protected community features.

```text
Implement Phase 15 only. Start with English, Urdu and Roman Urdu aliases for
service, animal and area queries. Show editable interpreted filters. Rank
eligible data using a documented evaluation set, stable tie-breaks and a
distance sort. Keep emergency ranking separate. Optional AI must be disabled
by default, produce validated filters only and never invent businesses,
availability or medical advice.

Add a separately switchable Lost & Found flow with approximate locations,
protected contact, photo controls, abuse reports, opt-in alerts and resolution.
Test ambiguous queries, Urdu RTL, unsupported terms, stale availability,
private contact protection and closed reports. Use mock alert delivery.
```

## P16 · Advanced 3D and mobile

**Solution** — Progressive enhancement with a measured performance budget.

```text
Implement Phase 16 only. Measure representative desktop and mobile map
performance first. Add optional selected-building highlighting when a reliable
geometry match exists, entrance and parking guidance from verified data,
reduced-motion camera transitions and responsive controls. Provide explicit
fallbacks for missing geometry, unavailable imagery, low-power devices and
WebGL failure. Keep third-party attribution visible.

Evaluate PWA installation and safe caching. Never cache private screens or
present stale emergency status as live. Use satellite, tours, indoor maps or
street imagery only when authorized assets and provider permissions exist.
Test 2D fallback, keyboard navigation, small screens, offline messages and
performance before and after. Document any deferred provider-dependent work.
```

## E2 · Expected completion report

```text
Phase and scope
Outcome                    PASS / PARTIAL / BLOCKED / FAIL
Problem and implemented solution
Changed files and preserved user edits
Data/API compatibility and migration impact
Checks                     Command or scenario | Environment | Result | Evidence
Browser coverage           Desktop / mobile, mocked / live provider
Skipped or blocked checks  Exact reason and remaining risk
Rollback                   Safe steps and data implications
Release decision           Ready for selected scope / outstanding items
Next recommended action    Recommendation only, no automatic next phase
```

### Verification reference

Project root se common checks neeche diye gaye hain. Pehle relevant test configuration inspect karein. Ye commands is planning document ki creation ke dauran execute nahi ki gayin.

| Check | Reference | Condition |
|---|---|---|
| Python regression | `python -m pytest -q` | Isolated test configuration |
| JS regression | `node --test --test-isolation=none tests_js/*.test.mjs` | Compatible Node runtime |
| Schema drift | `python -m flask --app run db check` | Fully migrated disposable database |
| Browser | `python -m scripts.verify_browser` | In-memory test app, installed npm packages and browser |
| PostgreSQL | [Verification script](../../scripts/verify_postgres.ps1) | Inspect first. Helper may recreate a migration database. Use separately verified disposable targets only |
| Patch quality | `git diff --check` and review new files | Preserve unrelated user work |

**First session recommendation** — Agar sirf review chahiye to E0. Agar fixes shuru karwani hain to E1 aur P06 dono copy karein. P07 ka decision P06 ke actual evidence par lein.
