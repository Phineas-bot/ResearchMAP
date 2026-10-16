"""The demonstration institution: ICT University's name with fictional people and research.

Owner decision on #44, 2026-10-16: the university and its two faculties are real names;
every person, proposal, thesis and publication below is invented for demonstration. Email
addresses use the reserved ``.test`` domain, so none can reach anyone.

The content is fixed, so every run of the seed creates the same institution.
"""

from __future__ import annotations

from dataclasses import dataclass

DOMAIN = "ictuniversity.test"
NOTICE = "Demonstration data: fictional research at ICT University."


@dataclass(frozen=True)
class Person:
    local: str
    name: str

    @property
    def email(self) -> str:
        return f"{self.local}@{DOMAIN}"


@dataclass(frozen=True)
class Department:
    code: str
    name: str
    coordinator: Person
    bsc: Person
    masters: Person
    faculty: Person
    supervisors: tuple[Person, Person]


@dataclass(frozen=True)
class Faculty:
    code: str
    name: str
    dean: Person
    departments: tuple[Department, ...]


@dataclass(frozen=True)
class Draft:
    title: str
    abstract: str
    keywords: tuple[str, ...]
    methodology: str
    area: str
    technology: str


ADMIN = Person("admin", "Ada Mbianda")
RESEARCH_ADMIN = Person("research.admin", "Grace Tabe Ayuk")


def _department(
    code: str,
    name: str,
    coordinator: str,
    researchers: tuple[str, str, str],
    supervisors: tuple[str, str],
) -> Department:
    lower = code.lower()
    return Department(
        code=code,
        name=name,
        coordinator=Person(f"coordinator.{lower}", coordinator),
        bsc=Person(f"{lower}.bsc", researchers[0]),
        masters=Person(f"{lower}.masters", researchers[1]),
        faculty=Person(f"{lower}.faculty", researchers[2]),
        supervisors=(
            Person(f"{lower}.supervisor1", supervisors[0]),
            Person(f"{lower}.supervisor2", supervisors[1]),
        ),
    )


FACULTIES: tuple[Faculty, ...] = (
    Faculty(
        code="ICT",
        name="Faculty of ICT",
        dean=Person("dean.ict", "Prof. Henriette Nkweti"),
        departments=(
            _department(
                "SE",
                "Software Engineering",
                "Dr. Felix Tamba",
                ("Cyril Ndoumbe", "Diane Ekotto", "Dr. Hugo Atemkeng"),
                ("Dr. Marc Fonkwa", "Dr. Esther Ngoume"),
            ),
            _department(
                "NS",
                "Networks and Security",
                "Dr. Mireille Abessolo",
                ("Gael Mbiandou", "Prisca Tabetsing", "Dr. Rene Ewondo"),
                ("Dr. Victor Achidi", "Dr. Nadine Kamdem"),
            ),
        ),
    ),
    Faculty(
        code="BMS",
        name="Faculty of BMS (Business Management and Sustainability)",
        dean=Person("dean.bms", "Prof. Samuel Eyong Tabi"),
        departments=(
            _department(
                "BM",
                "Business Management",
                "Dr. Laure Ngassa",
                ("Brice Fotsing", "Carine Mbella", "Dr. Paul Nkemayang"),
                ("Dr. Josiane Wandji", "Dr. Alain Mevoula"),
            ),
            _department(
                "SD",
                "Sustainable Development",
                "Dr. Odile Nsangou",
                ("Kevin Ateba", "Sandrine Djoumessi", "Dr. Martin Fokou"),
                ("Dr. Ruth Ayissi", "Dr. Thierry Mbouda"),
            ),
        ),
    ),
)

RESEARCH_AREAS: tuple[str, ...] = (
    "Cybersecurity",
    "Machine Learning",
    "Internet of Things",
    "Health Informatics",
    "Software Engineering Practice",
    "Computer Networks",
    "Entrepreneurship",
    "Sustainable Finance",
    "Supply Chain Management",
    "Environmental Management",
    "Digital Marketing",
    "Public Policy",
)

TECHNOLOGIES: tuple[str, ...] = (
    "Python",
    "PostgreSQL",
    "React",
    "TensorFlow",
    "ESP32",
    "LoRaWAN",
    "Wireshark",
    "Kubernetes",
    "R language",
    "Power BI",
    "QGIS",
    "Stata",
)

# Eight works per department, in this order (see seed_institution.STAGES):
# draft, submitted, returned, Master's in examiner review, BSc with corrections requested,
# BSc published with full text, faculty research published, BSc published then archived.
WORKS: dict[str, tuple[Draft, ...]] = {
    "SE": (
        Draft(
            "Static analysis of pull requests in student software projects",
            "Student teams rarely review each other's code before submission. This thesis "
            "will measure whether automated static analysis on pull requests reduces defects "
            "in the final submission.",
            ("static analysis", "code review", "software quality", "education"),
            "A controlled comparison of two cohorts, with defect counts from the final code.",
            "Software Engineering Practice",
            "Python",
        ),
        Draft(
            "A shared component library for university web portals",
            "University departments build similar web pages separately. The project designs "
            "a shared component library and measures how much development time it saves.",
            ("component library", "web development", "design systems"),
            "Build the library, rebuild three portal pages with it and compare effort.",
            "Software Engineering Practice",
            "React",
        ),
        Draft(
            "Technical debt in long-lived public sector information systems",
            "Public information systems often run for decades. The study surveys technical "
            "debt in four fictional ministry systems and proposes a repayment order.",
            ("technical debt", "legacy systems", "maintenance"),
            "Repository mining and interviews with maintainers, coded thematically.",
            "Software Engineering Practice",
            "PostgreSQL",
        ),
        Draft(
            "Automated test generation for mobile money transaction APIs",
            "Payment APIs need tests for many edge cases. The thesis generates tests from "
            "API specifications and measures the faults they find in a simulated service.",
            ("test generation", "API testing", "mobile money", "fault detection"),
            "Specification-based generation evaluated by mutation analysis on a simulator.",
            "Software Engineering Practice",
            "Python",
        ),
        Draft(
            "Continuous integration for small university software teams",
            "Small teams skip continuous integration because setup feels costly. The project "
            "builds a minimal template and records build failures caught before release.",
            ("continuous integration", "DevOps", "student teams"),
            "Template deployment in six teams over one semester, with build logs analysed.",
            "Software Engineering Practice",
            "Kubernetes",
        ),
        Draft(
            "Accessible design checks for campus web applications",
            "Many campus web pages fail basic accessibility rules. The project adds automated "
            "accessibility checks to the development process and tracks the issues fixed.",
            ("accessibility", "web applications", "automated testing", "WCAG"),
            "Automated audits before and after the checks, with issues counted by rule.",
            "Software Engineering Practice",
            "React",
        ),
        Draft(
            "Predicting late delivery in student software projects",
            "Supervisors learn too late that a project will miss its deadline. The research "
            "models early repository activity to predict late delivery.",
            ("project management", "prediction", "repository mining"),
            "Logistic models on anonymised activity from fictional past projects.",
            "Machine Learning",
            "Python",
        ),
        Draft(
            "A course registration system with offline support",
            "Students lose registrations when the network fails. The project builds a course "
            "registration system that queues changes offline and synchronises them safely.",
            ("offline first", "synchronisation", "registration"),
            "Build the system and test conflict handling under simulated outages.",
            "Software Engineering Practice",
            "PostgreSQL",
        ),
    ),
    "NS": (
        Draft(
            "Intrusion detection for campus Wi-Fi with lightweight models",
            "Campus Wi-Fi networks see many low-volume attacks. The thesis trains small "
            "models that run on access points to detect them.",
            ("intrusion detection", "wireless networks", "machine learning"),
            "Train on a public intrusion dataset and measure detection on the device.",
            "Cybersecurity",
            "TensorFlow",
        ),
        Draft(
            "Phishing awareness training measured by simulated campaigns",
            "Staff still open phishing messages. The project runs simulated campaigns before "
            "and after short training and compares the click rates.",
            ("phishing", "security awareness", "training"),
            "Two simulated campaigns with consenting fictional participants.",
            "Cybersecurity",
            "Python",
        ),
        Draft(
            "Network segmentation for university laboratories",
            "Laboratory machines share one flat network with administration. The study "
            "designs a segmentation plan and estimates the attack paths it removes.",
            ("network segmentation", "attack paths", "laboratories"),
            "Attack-graph modelling of the current and the proposed network.",
            "Computer Networks",
            "Wireshark",
        ),
        Draft(
            "LoRaWAN coverage planning for rural health centres",
            "Rural health centres need low-power links to report stock levels. The thesis "
            "plans LoRaWAN gateways and validates coverage with field measurements.",
            ("LoRaWAN", "coverage planning", "rural connectivity", "health"),
            "Propagation modelling checked against simulated field measurements.",
            "Internet of Things",
            "LoRaWAN",
        ),
        Draft(
            "Secure firmware updates for low-cost sensors",
            "Cheap sensors are rarely updated after deployment. The project builds signed "
            "over-the-air updates for a microcontroller and tests them against tampering.",
            ("firmware updates", "code signing", "IoT security"),
            "Build the update chain and run tampering and rollback tests.",
            "Internet of Things",
            "ESP32",
        ),
        Draft(
            "Detecting DNS tunnelling in university traffic",
            "Attackers hide data inside DNS queries. The project detects tunnelling from "
            "query statistics and evaluates it on recorded synthetic traffic.",
            ("DNS tunnelling", "traffic analysis", "anomaly detection"),
            "Feature extraction from synthetic captures and threshold evaluation.",
            "Cybersecurity",
            "Wireshark",
        ),
        Draft(
            "Quality of service for online lectures on shared links",
            "Online lectures stall when a shared link is busy. The research compares "
            "traffic shaping policies that keep lecture video smooth.",
            ("quality of service", "traffic shaping", "video streaming"),
            "Testbed experiments comparing three shaping policies.",
            "Computer Networks",
            "Kubernetes",
        ),
        Draft(
            "A password manager rollout for administrative staff",
            "Administrative staff reuse passwords across systems. The project pilots a "
            "password manager and measures reuse before and after.",
            ("password management", "usable security", "pilot study"),
            "Pilot with a fictional office, using surveys and anonymised audits.",
            "Cybersecurity",
            "PostgreSQL",
        ),
    ),
    "BM": (
        Draft(
            "Customer retention in small mobile retail shops",
            "Small phone shops lose customers to large chains. The thesis studies which "
            "after-sales services keep customers returning.",
            ("customer retention", "retail", "small business"),
            "Survey of fictional shop customers analysed with regression.",
            "Entrepreneurship",
            "Stata",
        ),
        Draft(
            "Le financement participatif des jeunes entreprises à Yaoundé",
            "Les jeunes entreprises accèdent difficilement au crédit bancaire. Ce projet "
            "étudie le financement participatif comme alternative pour les créateurs.",
            ("financement participatif", "entrepreneuriat", "crédit"),
            "Entretiens avec des créateurs fictifs et analyse thématique.",
            "Entrepreneurship",
            "R language",
        ),
        Draft(
            "Inventory practices of student-run campus businesses",
            "Campus businesses often run out of stock. The study compares how they track "
            "inventory and proposes simple controls.",
            ("inventory", "small business", "operations"),
            "Case studies of four fictional campus businesses.",
            "Supply Chain Management",
            "Power BI",
        ),
        Draft(
            "Digital marketing return on investment for local restaurants",
            "Restaurants spend on social media without measuring results. The thesis builds "
            "a simple measure of return on digital marketing.",
            ("digital marketing", "return on investment", "restaurants"),
            "Campaign data from fictional restaurants compared over six months.",
            "Digital Marketing",
            "Power BI",
        ),
        Draft(
            "Mentoring and survival of first-time entrepreneurs",
            "Many first businesses close within two years. The project studies whether "
            "mentoring programmes improve survival.",
            ("mentoring", "business survival", "entrepreneurship"),
            "Survival analysis of a fictional cohort of mentored and unmentored founders.",
            "Entrepreneurship",
            "R language",
        ),
        Draft(
            "Cash flow forecasting for market traders",
            "Market traders plan purchases without forecasts. The project designs a simple "
            "spreadsheet forecast and tests its accuracy.",
            ("cash flow", "forecasting", "traders"),
            "Forecasts compared with recorded fictional sales over twelve weeks.",
            "Sustainable Finance",
            "R language",
        ),
        Draft(
            "Pricing strategies of mobile data resellers",
            "Mobile data resellers compete on price and service. The research describes "
            "their pricing strategies and the margins they keep.",
            ("pricing", "resellers", "telecommunications"),
            "Structured interviews with fictional resellers and margin analysis.",
            "Digital Marketing",
            "Stata",
        ),
        Draft(
            "Employee motivation in family-owned businesses",
            "Family businesses struggle to motivate employees outside the family. The study "
            "compares the incentives they use.",
            ("motivation", "family business", "human resources"),
            "Survey of fictional employees analysed with descriptive statistics.",
            "Entrepreneurship",
            "Stata",
        ),
    ),
    "SD": (
        Draft(
            "Solar microgrids for off-grid secondary schools",
            "Many rural schools have no reliable electricity. The thesis sizes solar "
            "microgrids for schools and compares their cost with diesel generators.",
            ("solar energy", "microgrids", "schools", "cost analysis"),
            "Load profiling and lifecycle cost modelling for three fictional schools.",
            "Environmental Management",
            "Python",
        ),
        Draft(
            "Gestion des déchets plastiques dans les marchés urbains",
            "Les marchés urbains produisent beaucoup de déchets plastiques. Ce projet "
            "propose un système de tri et en estime les coûts.",
            ("déchets plastiques", "recyclage", "marchés urbains"),
            "Observation de marchés fictifs et estimation des coûts de collecte.",
            "Environmental Management",
            "QGIS",
        ),
        Draft(
            "Green bonds for municipal infrastructure",
            "Municipalities need funds for climate-resilient infrastructure. The study "
            "assesses whether green bonds suit medium-sized cities.",
            ("green bonds", "municipal finance", "climate"),
            "Comparative case analysis of fictional municipal budgets.",
            "Sustainable Finance",
            "R language",
        ),
        Draft(
            "Flood risk mapping for informal settlements",
            "Informal settlements flood every rainy season. The thesis maps flood risk from "
            "elevation and drainage data to guide planning.",
            ("flood risk", "mapping", "urban planning"),
            "GIS overlay of elevation, drainage and settlement layers.",
            "Environmental Management",
            "QGIS",
        ),
        Draft(
            "Water use efficiency in urban vegetable gardens",
            "Urban gardens use treated water inefficiently. The project tests drip "
            "irrigation and measures the water saved.",
            ("irrigation", "urban agriculture", "water"),
            "Paired plots with and without drip irrigation over one season.",
            "Environmental Management",
            "ESP32",
        ),
        Draft(
            "Carbon accounting for small manufacturers",
            "Small manufacturers cannot report their emissions. The project designs a "
            "simple carbon accounting method for them.",
            ("carbon accounting", "emissions", "manufacturing"),
            "Method design tested on three fictional manufacturers.",
            "Sustainable Finance",
            "Power BI",
        ),
        Draft(
            "Community forest management and household income",
            "Community forests promise income and conservation. The research studies how "
            "forest management rules affect household income.",
            ("community forestry", "livelihoods", "conservation"),
            "Household survey in fictional villages with regression analysis.",
            "Public Policy",
            "Stata",
        ),
        Draft(
            "Énergie solaire et revenus des petits commerçants",
            "L'électricité solaire peut prolonger les heures de vente. Ce projet mesure "
            "l'effet des kits solaires sur les revenus de petits commerçants.",
            ("énergie solaire", "revenus", "commerce"),
            "Comparaison de commerçants fictifs avec et sans kit solaire.",
            "Public Policy",
            "R language",
        ),
    ),
}

# Past works recorded through a historical import batch, three per faculty.
IMPORTS: dict[str, tuple[Draft, ...]] = {
    "SE": (
        Draft(
            "A library loan tracking system",
            "A web system to track library loans and send reminders.",
            ("library", "web system", "reminders"),
            "Design and build, with a usability test.",
            "Software Engineering Practice",
            "PostgreSQL",
        ),
        Draft(
            "Network monitoring dashboard for a campus",
            "A dashboard showing link usage and outages across a campus network.",
            ("network monitoring", "dashboard", "outages"),
            "Build and evaluate with network staff.",
            "Computer Networks",
            "Python",
        ),
        Draft(
            "Spam filtering with naive Bayes",
            "A spam filter for a university mail server using naive Bayes.",
            ("spam filtering", "naive Bayes", "email"),
            "Train and evaluate on a public corpus.",
            "Machine Learning",
            "Python",
        ),
    ),
    "BM": (
        Draft(
            "Microfinance and women-owned businesses",
            "How access to microfinance changes the growth of women-owned businesses.",
            ("microfinance", "women entrepreneurs", "growth"),
            "Survey and comparison of borrowers and non-borrowers.",
            "Sustainable Finance",
            "Stata",
        ),
        Draft(
            "Recyclage du papier dans les bureaux",
            "Une étude du recyclage du papier dans des bureaux administratifs.",
            ("recyclage", "papier", "bureaux"),
            "Audit des déchets et entretiens.",
            "Environmental Management",
            "R language",
        ),
        Draft(
            "Supplier selection in small food processors",
            "How small food processors choose and keep their suppliers.",
            ("supplier selection", "food processing", "procurement"),
            "Case studies and a simple scoring model.",
            "Supply Chain Management",
            "Power BI",
        ),
    ),
}
