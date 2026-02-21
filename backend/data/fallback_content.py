"""Comprehensive fallback regulatory content for demo purposes.

This ensures the demo always works even if all external PDF downloads fail.
Contains realistic regulatory text covering key African financial compliance topics.
"""

FALLBACK_DOCUMENTS: list[dict] = [
    {
        "title": "CBN AML/CFT Regulations 2022",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "category": "AML/CFT Regulations",
        "year": 2022,
        "url": "https://www.cbn.gov.ng",
        "content": """
CENTRAL BANK OF NIGERIA — AML/CFT REGULATIONS 2022 (Revised)

PART I: CUSTOMER DUE DILIGENCE (CDD) REQUIREMENTS

Section 1: General KYC Obligations
1.1 Every financial institution regulated by the Central Bank of Nigeria shall establish and maintain a comprehensive Know Your Customer (KYC) program that includes procedures for customer identification, verification, and ongoing monitoring.

1.2 Customer Identification Requirements for Individual Accounts:
(a) Full legal name as appearing on a valid government-issued identification document
(b) Date of birth
(c) Residential address (verified through utility bills not older than 3 months)
(d) Bank Verification Number (BVN) — mandatory for all account openings in Nigeria
(e) National Identification Number (NIN)
(f) Valid means of identification: International Passport, National ID Card, Driver's License, or Voter's Card
(g) Recent passport photograph
(h) Employment details and source of income

1.3 Customer Identification Requirements for Corporate Accounts:
(a) Certificate of Incorporation from the Corporate Affairs Commission (CAC)
(b) Memorandum and Articles of Association
(c) Board Resolution authorizing account opening
(d) Particulars of Directors (Form CAC 7)
(e) Allotment of Shares (Form CAC 2)
(f) Tax Identification Number (TIN)
(g) Identification and verification of all beneficial owners holding 5% or more interest
(h) BVN of all signatories
(i) Evidence of registered business address
(j) Proof of the company's source of funds

Section 2: Enhanced Due Diligence (EDD)
2.1 Financial institutions shall apply Enhanced Due Diligence measures in the following circumstances:
(a) Politically Exposed Persons (PEPs) — both domestic and foreign
(b) Customers from high-risk jurisdictions as identified by FATF
(c) Correspondent banking relationships
(d) Private banking relationships
(e) Transactions involving new technologies (virtual assets, digital currencies)
(f) Wire transfers above NGN 5,000,000 (Five Million Naira)
(g) Non-face-to-face business relationships

2.2 EDD for Politically Exposed Persons (PEPs):
(a) Senior management approval is required before establishing or continuing a business relationship with a PEP
(b) Reasonable measures must be taken to establish the source of wealth and source of funds
(c) Enhanced ongoing monitoring of the business relationship must be conducted
(d) PEP status extends to family members (spouse, children, parents, siblings) and close associates
(e) PEP classification remains for a minimum of 2 years after the person ceases to hold the public function

Section 3: Transaction Monitoring and Reporting
3.1 Suspicious Transaction Reports (STRs):
(a) All financial institutions shall file Suspicious Transaction Reports with the Nigeria Financial Intelligence Unit (NFIU) within 24 hours of identifying a suspicious transaction
(b) Suspicious transactions include but are not limited to: transactions inconsistent with the customer's known business profile, unusually complex transactions with no apparent economic purpose, and transactions involving high-risk jurisdictions
(c) There is no minimum threshold for filing an STR — any transaction deemed suspicious regardless of amount must be reported
(d) Failure to file STRs attracts penalties including fines of up to NGN 10,000,000 per violation

3.2 Currency Transaction Reports (CTRs):
(a) All cash transactions of NGN 5,000,000 (Five Million Naira) and above for individuals must be reported
(b) All cash transactions of NGN 10,000,000 (Ten Million Naira) and above for corporate entities must be reported
(c) Reports must be filed with NFIU within 7 days of the transaction
(d) Multiple transactions that appear structured to avoid reporting thresholds (structuring/smurfing) must also be reported

3.3 Cross-Border Currency Declaration:
(a) Any person entering or leaving Nigeria with cash or negotiable instruments exceeding USD 10,000 or its equivalent must declare to the Nigeria Customs Service
(b) Financial institutions facilitating international wire transfers must include complete originator and beneficiary information

PART II: RECORD KEEPING
4.1 All customer identification records must be maintained for a minimum of 5 years after the closure of the account or termination of the business relationship.
4.2 Transaction records must be maintained for a minimum of 5 years from the date of the transaction.
4.3 Records must be sufficient to permit reconstruction of individual transactions so as to provide evidence for prosecution of criminal activity.

PART III: PENALTIES FOR NON-COMPLIANCE
5.1 Financial institutions found in violation of these regulations shall be subject to:
(a) Monetary penalties ranging from NGN 2,000,000 to NGN 10,000,000 per violation
(b) Suspension or revocation of banking license for persistent non-compliance
(c) Personal liability of compliance officers and senior management
(d) Prohibition of specific business activities
(e) In 2024, the CBN imposed aggregate fines exceeding NGN 10.7 billion on Nigerian banks for AML/CFT compliance failures

5.2 The Chief Compliance Officer shall be personally responsible for ensuring adherence to these regulations and may face individual sanctions including removal from office.
""",
    },
    {
        "title": "Bank of Ghana Anti-Money Laundering Directive 2018",
        "country": "Ghana",
        "body": "Bank of Ghana",
        "category": "AML Directive",
        "year": 2018,
        "url": "https://www.bog.gov.gh",
        "content": """
BANK OF GHANA — ANTI-MONEY LAUNDERING AND COUNTERING THE FINANCING OF TERRORISM DIRECTIVE, 2018

PART I: CUSTOMER DUE DILIGENCE

Section 1: Customer Identification and Verification
1.1 All regulated financial institutions in Ghana shall conduct Customer Due Diligence (CDD) before:
(a) Establishing a business relationship
(b) Carrying out occasional transactions above GHS 20,000 (Twenty Thousand Ghana Cedis) or USD equivalent
(c) There is suspicion of money laundering or terrorist financing
(d) There are doubts about previously obtained customer identification data

1.2 Beneficial Ownership:
(a) Financial institutions shall identify and verify the identity of the beneficial owner of all accounts and transactions
(b) Beneficial owner means any natural person who ultimately owns or controls a customer, or on whose behalf a transaction is conducted
(c) For legal entities, the beneficial owner is any natural person holding 20% or more of the shares or voting rights
(d) For trusts, the beneficial owners include the settlor, trustee, protector, beneficiaries, and any other natural person exercising ultimate effective control

1.3 KYC Tiers for Ghana:
Tier 1 (Low Value Accounts - up to GHS 5,000 monthly transaction limit):
- Valid Ghana Card, Voter's ID, or Passport
- Recent photograph
- No proof of address required

Tier 2 (Medium Value - up to GHS 30,000 monthly):
- All Tier 1 requirements plus
- Proof of address (utility bill within 3 months)
- Tax Identification Number (TIN)

Tier 3 (Full KYC - unlimited transactions):
- All Tier 2 requirements plus
- Employer letter or business registration
- Source of funds documentation
- Enhanced verification procedures

Section 2: Suspicious Transaction Reporting
2.1 All financial institutions shall report suspicious transactions to the Financial Intelligence Centre (FIC) of Ghana.
2.2 Reports must be filed within 24 hours of the transaction being identified as suspicious.
2.3 The threshold for mandatory reporting of cash transactions is GHS 20,000 or its equivalent in foreign currency.
2.4 Any transaction that appears to involve proceeds of criminal activity, regardless of amount, must be reported.
2.5 Tipping off — informing the customer that an STR has been filed — is a criminal offense punishable by up to 5 years imprisonment.

Section 3: Transaction Monitoring
3.1 Financial institutions shall implement automated transaction monitoring systems capable of:
(a) Detecting unusual patterns of transactions
(b) Identifying transactions above prescribed thresholds
(c) Flagging transactions involving high-risk jurisdictions
(d) Monitoring transactions against sanctions lists (UN, OFAC, EU)

3.2 Wire Transfer Requirements:
(a) All wire transfers of GHS 5,000 or more must include complete originator information
(b) Beneficiary institutions must have effective risk-based procedures for identifying wire transfers lacking required information

Section 4: Penalties
4.1 Penalties for non-compliance with AML/CFT directives include:
(a) Administrative penalties up to GHS 6,000,000 for institutions
(b) Personal liability for compliance officers
(c) Revocation of operating license
(d) Criminal prosecution under the Anti-Money Laundering Act, 2008 (Act 749)
""",
    },
    {
        "title": "FATF 40 Recommendations — Key Requirements",
        "country": "International",
        "body": "FATF",
        "category": "AML/CFT Standards",
        "year": 2023,
        "url": "https://www.fatf-gafi.org",
        "content": """
FINANCIAL ACTION TASK FORCE (FATF) — THE 40 RECOMMENDATIONS (Updated 2023)

The FATF Recommendations set out a comprehensive framework for combating money laundering, terrorist financing, and proliferation financing. These are the global standards that all countries, including African nations, are assessed against.

RECOMMENDATION 10: CUSTOMER DUE DILIGENCE (CDD)
Financial institutions should be required to undertake CDD measures when:
(a) Establishing business relationships
(b) Carrying out occasional transactions above USD/EUR 15,000
(c) There is a suspicion of ML/TF
(d) The institution has doubts about the veracity of previously obtained data

CDD measures include:
- Identifying the customer and verifying identity using reliable, independent source documents
- Identifying the beneficial owner and taking reasonable measures to verify identity
- Understanding the purpose and intended nature of the business relationship
- Conducting ongoing due diligence on the business relationship

RECOMMENDATION 12: POLITICALLY EXPOSED PERSONS (PEPs)
Financial institutions should be required to:
(a) Have appropriate risk management systems to determine whether a customer or beneficial owner is a PEP
(b) For foreign PEPs: obtain senior management approval, take reasonable measures to establish source of wealth and funds, conduct enhanced ongoing monitoring
(c) For domestic PEPs and international organization PEPs: apply same measures where higher risks are identified
(d) Requirements for PEPs should apply to family members and close associates

RECOMMENDATION 20: REPORTING OF SUSPICIOUS TRANSACTIONS
If a financial institution suspects or has reasonable grounds to suspect that funds are the proceeds of criminal activity or are related to terrorist financing, it should be required by law to report promptly its suspicions to the Financial Intelligence Unit (FIU).

RECOMMENDATION 22: CUSTOMER DUE DILIGENCE FOR DNFBPs
Designated Non-Financial Businesses and Professions (DNFBPs) including casinos, real estate agents, dealers in precious metals, lawyers, and accountants should be subject to CDD requirements.

FATF GREYLIST — AFRICAN COUNTRIES (as of 2024):
The following African countries are on the FATF list of "Jurisdictions under Increased Monitoring" (commonly known as the greylist):
1. Nigeria — Added February 2023. Deficiencies identified in beneficial ownership transparency, TF investigations, and sanctions implementation
2. South Africa — Added February 2023. Strategic deficiencies in AML/CFT framework, particularly regarding TF prosecutions and beneficial ownership
3. Tanzania — Added October 2022. Identified deficiencies in ML investigations, beneficial ownership, and TF risk assessment
4. Democratic Republic of Congo — Ongoing monitoring for AML/CFT deficiencies
5. Mozambique — Under increased monitoring
6. Mali — Monitoring continues

Implications of FATF Greylisting for African Countries:
(a) Increased scrutiny from international correspondent banks
(b) Higher compliance costs for cross-border transactions
(c) Potential reduction in foreign direct investment
(d) Enhanced due diligence requirements imposed by foreign financial institutions on transactions involving greylisted countries
(e) Reputational damage affecting the entire financial sector
(f) Risk of being moved to the "blacklist" (High-Risk Jurisdictions subject to a Call for Action) if deficiencies are not addressed
(g) Correspondent banking relationships may be terminated (de-risking), particularly affecting remittance flows

FATF TRAVEL RULE (RECOMMENDATION 16):
For wire transfers of USD/EUR 1,000 or more, financial institutions must include and transmit:
- Originator: name, account number, address (or national identity number, or date and place of birth)
- Beneficiary: name and account number
This applies to both cross-border and domestic wire transfers.
""",
    },
    {
        "title": "Nigeria Financial Intelligence Unit (NFIU) Reporting Requirements",
        "country": "Nigeria",
        "body": "NFIU",
        "category": "Reporting Requirements",
        "year": 2022,
        "url": "https://www.nfiu.gov.ng",
        "content": """
NIGERIA FINANCIAL INTELLIGENCE UNIT (NFIU) — REPORTING GUIDELINES AND REQUIREMENTS

Section 1: Mandate and Scope
1.1 The NFIU is Nigeria's Financial Intelligence Unit established under the NFIU Act 2018 (as amended). It is the sole national centre for receiving, analyzing, and disseminating financial intelligence reports.

1.2 All financial institutions, Designated Non-Financial Businesses and Professions (DNFBPs), and Virtual Asset Service Providers (VASPs) operating in Nigeria are required to submit reports to the NFIU.

Section 2: Types of Reports
2.1 Suspicious Transaction Reports (STRs):
- Must be filed within 24 hours of the transaction being identified as suspicious
- No monetary threshold — all suspicious transactions must be reported regardless of amount
- Filed through the NFIU goAML portal (goaml.nfiu.gov.ng)
- Each STR must include: subject details, transaction details, reason for suspicion, supporting documentation

2.2 Currency Transaction Reports (CTRs):
- Individual cash transactions of NGN 5,000,000 and above
- Corporate cash transactions of NGN 10,000,000 and above
- Must be filed within 7 business days
- Includes deposits, withdrawals, currency exchange, and monetary instrument purchases

2.3 International Funds Transfer Reports (IFTRs):
- All international electronic fund transfers must be reported
- No minimum threshold for reporting
- Must include complete originator and beneficiary information per FATF Recommendation 16

2.4 Foreign Currency Transaction Reports (FCTRs):
- All foreign currency transactions exceeding USD 1,000 or equivalent

Section 3: Compliance Requirements
3.1 Every reporting entity must:
(a) Designate a Chief Compliance Officer (CCO) and register them with the NFIU
(b) Implement automated transaction monitoring systems
(c) Conduct regular AML/CFT training for all staff (minimum annually)
(d) Maintain records for at least 5 years
(e) Conduct institutional ML/TF risk assessments annually

3.2 The NFIU conducts regular compliance examinations. Non-compliant entities face:
(a) Fines up to NGN 5,000,000 per violation
(b) Referral to the CBN or other primary regulator for additional sanctions
(c) Criminal prosecution of responsible officers

Section 4: Recent Enforcement Actions
4.1 In 2023-2024, the CBN in coordination with NFIU imposed significant penalties on Nigerian banks:
- Heritage Bank: License revoked (June 2024) — multiple regulatory failures including AML deficiencies
- Several Tier 1 banks received aggregate fines exceeding NGN 10.7 billion for systemic AML/CFT compliance failures
- Multiple compliance officers were removed from their positions for failure to maintain adequate monitoring systems
""",
    },
    {
        "title": "KYC Requirements for Mobile Money Operators in Africa",
        "country": "International",
        "body": "Multiple Regulators",
        "category": "Digital Identity / KYC",
        "year": 2023,
        "url": "https://www.gsma.com",
        "content": """
KYC REQUIREMENTS FOR MOBILE MONEY OPERATORS (MMOs) IN AFRICA

Overview:
Mobile money has become the dominant financial services channel in many African countries, with operators like MTN Mobile Money, Vodafone M-Pesa, and Airtel Money serving hundreds of millions of customers. Regulators have established tiered KYC frameworks to balance financial inclusion with AML/CFT compliance.

NIGERIA — CBN TIERED KYC FRAMEWORK FOR MOBILE MONEY:

Tier 1 (Basic/Minimum KYC):
- Requirements: Name, date of birth, phone number, photograph, BVN or NIN
- Transaction limit: NGN 300,000 daily; NGN 1,000,000 monthly cumulative
- Balance limit: NGN 1,000,000
- Allowed services: Domestic transfers, bill payments, airtime purchase

Tier 2 (Standard KYC):
- Requirements: All Tier 1 plus valid ID (National ID, Voter's Card, Driver's License, International Passport), proof of address
- Transaction limit: NGN 500,000 daily; NGN 5,000,000 monthly
- Balance limit: NGN 5,000,000
- Additional services: Merchant payments, savings products

Tier 3 (Enhanced KYC):
- Requirements: Full bank-level KYC including face-to-face verification, employment/business details, source of funds
- No transaction limits (subject to monitoring)
- Full range of financial services

GHANA — BANK OF GHANA E-MONEY TIERS:

Minimum KYC:
- Ghana Card number only
- Monthly transaction limit: GHS 5,000
- Balance limit: GHS 1,000

Medium KYC:
- Ghana Card + utility bill or employer letter
- Monthly limit: GHS 20,000
- Balance limit: GHS 10,000

Enhanced KYC:
- Full CDD documentation
- Unlimited transactions (subject to monitoring)

KENYA — CBK MOBILE MONEY REGULATIONS:

Small Account:
- National ID or Passport number
- Daily limit: KES 150,000
- Monthly limit: KES 300,000

Standard Account:
- Full KYC with verified ID and proof of address
- Daily limit: KES 300,000
- Monthly limit: KES 1,000,000

AGENT REQUIREMENTS:
All mobile money agents across African jurisdictions must:
(a) Register with the mobile money operator and the financial regulator
(b) Maintain transaction records for at least 5 years
(c) Verify customer identity for transactions above prescribed thresholds
(d) Report suspicious transactions through the mobile money operator's compliance system
(e) Complete AML/CFT training before commencing operations and annually thereafter
""",
    },
    {
        "title": "Banks and Other Financial Institutions Act 2020 (BOFIA)",
        "country": "Nigeria",
        "body": "Federal Government of Nigeria",
        "category": "Banking Legislation",
        "year": 2020,
        "url": "https://www.cbn.gov.ng",
        "content": """
BANKS AND OTHER FINANCIAL INSTITUTIONS ACT (BOFIA) 2020 — KEY PROVISIONS

PART I: LICENSING OF BANKS
Section 2: No person shall carry on any banking business in Nigeria except under a valid license granted by the CBN.
Section 3: Minimum capital requirements for commercial banks:
(a) National: NGN 25 billion
(b) Regional: NGN 10 billion
(c) Specialized (Merchant, Non-Interest): NGN 15 billion

PART V: DUTIES OF LICENSED INSTITUTIONS

Section 28: Returns and Information
28.1 Every bank shall submit to the CBN at prescribed intervals returns showing its assets and liabilities.
28.2 The CBN may require any bank to furnish information relating to the business of the bank.

Section 30: Anti-Money Laundering Obligations
30.1 Every financial institution shall:
(a) Develop and implement internal AML/CFT policies, procedures, and controls
(b) Designate compliance officers at management level
(c) Establish an independent audit function to test the AML/CFT program
(d) Implement ongoing employee training programs
(e) Screen employees for integrity and competence (fit and proper requirements)

Section 31: Customer Due Diligence
31.1 Financial institutions shall identify, assess, and take effective action to mitigate ML/TF risks.
31.2 Risk-Based Approach: Institutions may apply simplified CDD for verified low-risk customers and must apply EDD for higher-risk categories.

PART VIII: OFFENCES AND PENALTIES

Section 56: Penalties for Operating Without License
Any person who carries on banking business without a valid license commits an offence and is liable on conviction to imprisonment for not less than 10 years or a fine of not less than NGN 50,000,000.

Section 57: Penalty for False Statements
Any director, manager, or officer of a bank who knowingly makes false statements in returns or reports commits an offence punishable by imprisonment for up to 3 years or a fine of NGN 5,000,000.

Section 59: Penalties for AML/CFT Violations
59.1 Failure to maintain adequate AML/CFT controls: Fine up to NGN 10,000,000 per instance
59.2 Failure to file suspicious transaction reports: Fine up to NGN 5,000,000 per unreported transaction plus personal liability of the compliance officer
59.3 The CBN may revoke the license of any bank that persistently fails to comply with AML/CFT requirements
59.4 Directors and senior management may be held personally liable and prohibited from holding positions in financial institutions for up to 10 years

Section 60: CBN Administrative Sanctions
The CBN has broad powers to impose administrative sanctions including:
(a) Monetary penalties
(b) Removal of directors and management
(c) Restriction or suspension of specific business activities
(d) Appointment of interim management
(e) Revocation of license
""",
    },
    {
        "title": "South Africa Financial Intelligence Centre Act (FICA)",
        "country": "South Africa",
        "body": "Financial Intelligence Centre",
        "category": "AML/CFT Legislation",
        "year": 2001,
        "url": "https://www.fic.gov.za",
        "content": """
FINANCIAL INTELLIGENCE CENTRE ACT 38 OF 2001 (as amended) — SOUTH AFRICA

CHAPTER 3: CUSTOMER DUE DILIGENCE

Section 21: Duty to Identify Clients
21.1 Accountable institutions must establish and verify the identity of:
(a) A prospective client before establishing a business relationship or concluding a single transaction above the prescribed threshold
(b) Any person acting on behalf of a client
(c) Beneficial owners of all accounts and transactions

21.2 Identification Requirements:
- Natural persons: Full name, date of birth, identity number (South African ID or passport), residential address, tax number
- Legal persons: Registration number (CIPC), registered address, identification of all beneficial owners holding 5% or more interest, identification of all managers and persons authorized to act on behalf of the entity

Section 21A: Risk Management and Compliance Programme (RMCP)
Every accountable institution must develop, implement, maintain, and update an RMCP that must:
(a) Enable the institution to identify, assess, and monitor ML/TF/PF risks
(b) Determine adequate measures to mitigate identified risks
(c) Include internal rules, training, compliance officer appointment, and compliance monitoring

Section 22: Additional Due Diligence for Correspondent Banking
22.1 South African banks must conduct enhanced due diligence when establishing or maintaining correspondent banking relationships, including:
(a) Gathering sufficient information about the respondent institution to understand the nature of its business
(b) Determining from publicly available information the reputation of the institution and the quality of supervision
(c) Assessing the respondent institution's AML/CFT controls
(d) Obtaining approval from senior management before establishing new correspondent relationships

Section 28: Duty to Report Suspicious or Unusual Transactions
28.1 Every accountable institution that suspects that a transaction or series of transactions may involve:
(a) Proceeds of unlawful activities
(b) Terrorist financing or proliferation financing
must within the prescribed period report such transaction to the Financial Intelligence Centre (FIC).

28.2 The report must be filed within 15 business days of identifying the suspicious activity.
28.3 There is no minimum monetary threshold for reporting suspicious transactions.

Section 29: Cash Threshold Reports
29.1 Cash transactions above ZAR 24,999.99 must be reported to the FIC.
29.2 Reports must be filed within 2 business days.

PENALTIES:
Section 46D: Administrative sanctions for non-compliance:
(a) A caution or reprimand
(b) A directive to take remedial action
(c) Restriction or suspension of business activities
(d) An administrative penalty not exceeding ZAR 50,000,000

Section 68: Criminal penalties for failure to report:
Imprisonment not exceeding 15 years or a fine not exceeding ZAR 100,000,000.
""",
    },
    {
        "title": "Ghana Financial Intelligence Centre (FIC) Requirements",
        "country": "Ghana",
        "body": "Ghana Financial Intelligence Centre",
        "category": "Reporting Requirements",
        "year": 2020,
        "url": "https://www.fic.gov.gh",
        "content": """
GHANA FINANCIAL INTELLIGENCE CENTRE (FIC) — COMPLIANCE REQUIREMENTS

ESTABLISHMENT AND MANDATE:
The Financial Intelligence Centre of Ghana was established under the Anti-Money Laundering Act, 2008 (Act 749) as amended by the Anti-Money Laundering (Amendment) Act, 2014 (Act 874). It serves as Ghana's Financial Intelligence Unit (FIU) responsible for receiving, analyzing, and disseminating financial intelligence.

REPORTING OBLIGATIONS:

1. Suspicious Transaction Reports (STRs):
- All accountable institutions must report suspicious transactions to the FIC
- Reports must be filed within 24 hours of the transaction being deemed suspicious
- No minimum threshold — all suspicious transactions regardless of value must be reported
- Filed through the FIC's goAML reporting platform
- Failure to report is a criminal offense under Act 749

2. Cash Transaction Reports (CTRs):
- Cash transactions exceeding GHS 20,000 or foreign currency equivalent of USD 5,000 must be reported
- Reports filed within 5 working days of the transaction
- Includes deposits, withdrawals, currency exchanges, and purchases of monetary instruments

3. Electronic Funds Transfer Reports:
- Cross-border electronic transfers of GHS 20,000 and above must be reported
- Must include full originator and beneficiary information

4. Terrorism Financing Reports:
- Any transaction suspected to be related to terrorism financing must be reported immediately
- No threshold applies

COMPLIANCE PROGRAMME REQUIREMENTS:
Every accountable institution in Ghana must:
(a) Appoint a Money Laundering Reporting Officer (MLRO) and register with the FIC
(b) Implement a written AML/CFT compliance programme approved by the board
(c) Conduct ML/TF risk assessments of the institution's business
(d) Implement risk-based CDD procedures
(e) Maintain adequate record-keeping systems (minimum 6 years)
(f) Provide regular AML/CFT training to all staff
(g) Implement an independent audit function for the AML programme
(h) Screen all employees for fitness and probity

SANCTIONS AND ENFORCEMENT:
The FIC may impose the following penalties:
(a) Written warnings for minor infractions
(b) Administrative penalties of up to GHS 6,000,000 for institutions
(c) Referral to the Attorney-General for criminal prosecution
(d) Recommendation to the Bank of Ghana or other sectoral regulator for license revocation

Under Act 749 and its amendments:
- Money laundering carries a penalty of imprisonment for not less than 12 months and not more than 10 years
- Failure to report suspicious transactions: imprisonment up to 5 years or fine up to GHS 60,000 or both
- Tipping off: imprisonment up to 5 years
""",
    },
]
