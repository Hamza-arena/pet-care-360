# PetCare 360 - Client Presentation & Demonstration Guide

This guide gives you the exact click-by-click steps to present PetCare 360 to clinic stakeholders. It showcases the complete receptionist, doctor, and administrator daily workflows starting from an empty system.

---

### ⏱️ Quick Preparation Before Demo
Ensure your server is running:
```bash
python wsgi.py
```
Open your browser to: **`http://127.0.0.1:5000`**

---

### Step 1: First-Run Setup Screen (`/setup`)
*Demonstrates: Zero hardcoded data, instant empty-database onboarding.*
1. Navigate to `http://127.0.0.1:5000/`.
2. Notice that the system automatically detects a new database and opens the **First-Run Setup Screen**.
3. Fill in the clinic setup form:
   - **Clinic Name**: `Central Veterinary Hospital`
   - **Phone**: `+92 51 2233445`
   - **Email**: `info@centralvet.com`
   - **Currency**: `PKR`
   - **Tax Rate**: `16.00` %
   - **Appointment Slot Length**: `30` minutes
   - **Admin Name**: `Hamza Admin`
   - **Admin Email**: `admin@centralvet.com`
   - **Admin Username**: `admin`
   - **Password**: `AdminPass123!` (or your chosen password)
4. Click **Complete Setup & Launch Clinic**.
5. You are immediately logged in to the **Hospital Dashboard**!

---

### Step 2: Clinic Settings & Branding (`/admin/settings`)
*Demonstrates: Clinic custom branding, invoice prefix, and payment channels.*
1. On the left sidebar, click **Clinic Settings** (under Clinic Administration).
2. Note the configurable fields:
   - Invoice prefix: `INV-`
   - Receipt footer text: `Thank you for trusting Central Veterinary Hospital with your beloved pet!`
   - Active payment methods: Verify `Cash`, `Credit Card`, `Bank Transfer`, `JazzCash / Easypaisa` are listed.
3. Click **Save Settings**. A confirmation toast appears.

---

### Step 3: Add a Veterinarian (`/admin/vets`)
*Demonstrates: Full doctor profile management, license verification, consultation fee, and schedule.*
1. On the left sidebar, click **Veterinarians (Vets)**.
2. Click **+ Add Veterinarian**.
3. Fill in the doctor's details:
   - **Full Name**: `Dr. Ayesha Malik`
   - **Email**: `ayesha.vet@centralvet.com`
   - **Username**: `dr_ayesha`
   - **Password**: `DoctorPass123!`
   - **License / Registration No**: `PVMC-VET-2024-889`
   - **Specialization**: `Small Animal Surgery & Canine Medicine`
   - **Consultation Fee (PKR)**: `2000.00`
   - **Phone**: `+92 301 5566778`
4. Click **Save Veterinarian Profile**.
5. Dr. Ayesha appears in the list with her license badge, fee, and active status.

---

### Step 4: Add Front Desk Staff (`/admin/staff`)
*Demonstrates: Role-based access control (RBAC) and staff management.*
1. On the left sidebar, click **Clinic Staff**.
2. Click **+ Add Staff Member**.
3. Fill in:
   - **Full Name**: `Bilal Ahmed`
   - **Email**: `bilal.reception@centralvet.com`
   - **Username**: `bilal_staff`
   - **Password**: `StaffPass123!`
   - **Assigned Role**: `Receptionist`
   - **Job Title**: `Senior Receptionist`
   - **Phone**: `+92 333 4455667`
4. Click **Save Staff Profile**.
5. Bilal is now provisioned with Receptionist credentials.

---

### Step 5: Configure Services & Price List (`/admin/services`)
*Demonstrates: Admin-managed tariffs without database or code modifications.*
1. On the left sidebar, click **Services & Price List**.
2. Click **+ Add New Service**.
3. Add a consultation service:
   - **Service Name**: `General Medical Consultation`
   - **Category**: `Consultation`
   - **Standard Price (PKR)**: `2000.00`
   - **Duration**: `30` mins
   - Click **Save Clinical Service**.
4. Click **+ Add New Service** again to add a vaccination:
   - **Service Name**: `Rabies Immunization (Annual)`
   - **Category**: `Vaccination`
   - **Standard Price (PKR)**: `1800.00`
   - Click **Save Clinical Service**.
5. Both services are immediately available in the clinical billing catalog.

---

### Step 6: Pet Owner & Pet Intake (`/owners`)
*Demonstrates: Rapid receptionist intake workflow, phone search, and patient profile.*
1. On the sidebar, click **Pet Owners & Clients** (or the quick button on Dashboard).
2. Click **+ Register Owner**.
3. Fill in owner information:
   - **First Name**: `Zainab`
   - **Last Name**: `Khan`
   - **Phone**: `+92 321 9876543` (indexed for search)
   - **Email**: `zainab.khan@gmail.com`
   - **Address**: `House 14, F-7/2, Islamabad`
   - Click **Save Pet Owner**.
4. On Zainab's profile page, click **+ Add Pet for this Owner**.
5. Fill in the Pet's details:
   - **Pet Name**: `Leo`
   - **Species**: `Dog` (or `Cat`)
   - **Breed**: `Golden Retriever`
   - **Gender**: `Male (Neutered)`
   - **Date of Birth**: Choose a date ~2 years ago
   - **Weight (kg)**: `28.5`
   - **Microchip No**: `985141002345678`
   - **Status**: `Active`
   - Click **Save Pet Profile**.
6. Leo's clinical dossier is created.

---

### Step 7: Book an Appointment (`/appointments`)
*Demonstrates: Slot scheduling, doctor assignment, double-booking prevention, and walk-in queue tokens.*
1. Click **Appointments** on the sidebar.
2. Click **Book Appointment** (or **Walk-in Intake** for immediate tokens).
3. Select:
   - **Pet**: `Leo (Zainab Khan)`
   - **Veterinarian**: `Dr. Ayesha Malik`
   - **Date**: Today's date
   - **Time Slot**: `10:00 AM`
   - **Reason**: `Routine Annual Health Checkup & Vaccination`
4. Click **Schedule Appointment**.
5. The appointment appears on the queue and calendar with status `Scheduled` and a queue token.

---

### Step 8: Consultation & Medical Record (`/medical`)
*Demonstrates: Clinical examination, vitals, diagnostic attachments, and printable prescription.*
1. On the appointment or via **Medical Records** on sidebar, click **New Clinical Record** for Leo.
2. Fill in:
   - **Doctor**: `Dr. Ayesha Malik`
   - **Vitals**: Weight `28.5 kg`, Temperature `38.6 °C`
   - **Chief Complaint**: `Healthy energetic dog presented for routine checkup and booster.`
   - **Diagnosis**: `Healthy canine, no cardiac or respiratory abnormalities.`
   - **Treatment Plan**: `Administered annual rabies booster. Advised nutritional maintenance.`
   - **Follow-up Date**: 14 days ahead.
3. Under **Attachments & Reports**: Click **Upload Diagnostic Document** and upload any sample PDF or image (e.g. lab report or X-ray).
4. Under **Prescriptions**: Click **Add Medication** (e.g. `Multivitamin Tablets 100mg`, 1 tablet daily for 30 days).
5. Click **Save Consultation Record**.
6. Click **Print Prescription** to demonstrate the clinic-branded Rx printable sheet.

---

### Step 9: Billing, Invoice & Payment Collection (`/billing`)
*Demonstrates: Catalog quick-add, balance tracking, multiple payment modes, and partial payments.*
1. Click **Billing & Invoices** on the sidebar (or click "Generate Invoice" directly from Leo's consultation).
2. Select Client `Zainab Khan` and Pet `Leo`. Click **Create Invoice**.
3. Under **Quick Add Service** on the right panel:
   - Select `General Medical Consultation` (PKR 2000.00) &rarr; Click **Add**.
   - Select `Rabies Immunization (Annual)` (PKR 1800.00) &rarr; Click **Add**.
4. The line items table dynamically computes:
   - Subtotal: `PKR 3800.00`
   - Total Amount: `PKR 3800.00`
   - Balance Due: `PKR 3800.00`
5. Under **Collect Payment**:
   - **Payment Method**: Select `JazzCash / Easypaisa` (or `Cash` / `Card`)
   - **Amount**: Enter `3800.00` (or `2000.00` to show partial payment handling)
   - **Transaction Ref**: `JC-TXN-998822`
   - Click **Record Payment**.
6. The invoice status turns green: **Paid in Full** (or amber "Partially Paid" if partial).

---

### Step 10: Server-Side PDF Receipts & WhatsApp Sharing
*Demonstrates: Immutable server-side generation, dual A4 / 80mm thermal formats, and WhatsApp sharing.*
1. On the invoice header:
   - Click **A4 PDF**: The server serves a pixel-perfect formal clinical receipt with clinic logo, line items, and financial summary.
   - Click **Thermal (80mm)**: The server generates an 80mm slip layout formatted for thermal receipt rolls.
   - Click **WhatsApp**: Opens WhatsApp Web / Mobile with a pre-composed greeting and invoice summary ready to send to the owner.
2. Explain the **Void Workflow**:
   - Show the **Void** button.
   - Explain that issued invoices cannot be silently edited or deleted; voiding records an audit reason and burns an immutable `VOID` watermark onto the PDF snapshot.

---

### Step 11: Reports & Analytics (`/reports`)
*Demonstrates: Real-time business intelligence, doctor productivity, and stock valuation.*
1. Click **Reports & Analytics** on the sidebar.
2. Point out the KPI cards:
   - Period Revenue Collected
   - Total Invoiced
   - Outstanding Accounts Receivable
   - Consultations Count
3. Explore the tabs:
   - **Daily Revenue**: Day-by-day collection breakdown.
   - **Revenue per Vet**: Dr. Ayesha's consultations count and total billed.
   - **Top Clinical Services**: Most requested services.
   - **Outstanding Balances**: Unpaid invoices and debtor aging.
   - **Stock Valuation**: Total pharmacy inventory value and low-stock alerts.
4. Click **Export Summary PDF** or **Revenue CSV** to demonstrate instant export.

---

### Step 12: Compliance Audit Trail (`/admin/audit-logs`)
*Demonstrates: Enterprise traceability and regulatory compliance.*
1. Click **Audit Trails** on the sidebar.
2. View the complete timeline of who created, edited, paid, or voided every record with exact timestamps and IP addresses.

---

### 🎉 Conclusion of Demo
Highlight that:
- **Zero code or database changes** were required at any step.
- The entire workflow—from initial installation to doctor schedules, billing, and PDF receipts—is 100% manageable by non-technical clinic staff.
