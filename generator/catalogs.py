"""Static reference data: Costa Rican geography, names, occupations, products,
expense categories and fictitious merchants.

Every merchant name here is invented. No real company or brand is used.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Geography: (province, canton, region, population weight inside the province)
# Regions follow MIDEPLAN's planning regions (simplified to one per canton).
# ---------------------------------------------------------------------------
PROVINCE_WEIGHTS = {
    "San José": 0.32,
    "Alajuela": 0.21,
    "Cartago": 0.11,
    "Heredia": 0.11,
    "Guanacaste": 0.08,
    "Puntarenas": 0.09,
    "Limón": 0.08,
}

CANTONS = [
    # province, canton, region, weight
    ("San José", "San José", "Central", 0.35),
    ("San José", "Desamparados", "Central", 0.22),
    ("San José", "Goicoechea", "Central", 0.13),
    ("San José", "Escazú", "Central", 0.10),
    ("San José", "Pérez Zeledón", "Brunca", 0.20),
    ("Alajuela", "Alajuela", "Central", 0.40),
    ("Alajuela", "San Carlos", "Huetar Norte", 0.30),
    ("Alajuela", "Grecia", "Central", 0.15),
    ("Alajuela", "San Ramón", "Central", 0.15),
    ("Cartago", "Cartago", "Central", 0.45),
    ("Cartago", "La Unión", "Central", 0.25),
    ("Cartago", "Paraíso", "Central", 0.15),
    ("Cartago", "Turrialba", "Central", 0.15),
    ("Heredia", "Heredia", "Central", 0.40),
    ("Heredia", "Santo Domingo", "Central", 0.20),
    ("Heredia", "Barva", "Central", 0.15),
    ("Heredia", "Sarapiquí", "Huetar Norte", 0.25),
    ("Guanacaste", "Liberia", "Chorotega", 0.40),
    ("Guanacaste", "Nicoya", "Chorotega", 0.25),
    ("Guanacaste", "Santa Cruz", "Chorotega", 0.35),
    ("Puntarenas", "Puntarenas", "Pacífico Central", 0.40),
    ("Puntarenas", "Garabito", "Pacífico Central", 0.15),
    ("Puntarenas", "Osa", "Brunca", 0.20),
    ("Puntarenas", "Corredores", "Brunca", 0.25),
    ("Limón", "Limón", "Huetar Caribe", 0.35),
    ("Limón", "Pococí", "Huetar Caribe", 0.35),
    ("Limón", "Siquirres", "Huetar Caribe", 0.15),
    ("Limón", "Talamanca", "Huetar Caribe", 0.15),
]

# Cantons that host a branch. Clients in other cantons use their province's
# first branch in this list.
BRANCH_CANTONS = [
    "San José",
    "Desamparados",
    "Escazú",
    "Pérez Zeledón",
    "Alajuela",
    "San Carlos",
    "Grecia",
    "Cartago",
    "Turrialba",
    "Heredia",
    "Sarapiquí",
    "Liberia",
    "Santa Cruz",
    "Puntarenas",
    "Corredores",
    "Limón",
    "Pococí",
]

# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------
FIRST_NAMES_F = [
    "María",
    "Ana",
    "Laura",
    "Sofía",
    "Valeria",
    "Daniela",
    "Fernanda",
    "Carolina",
    "Gabriela",
    "Andrea",
    "Natalia",
    "Mariana",
    "Paola",
    "Karla",
    "Silvia",
    "Raquel",
    "Melissa",
    "Priscilla",
    "Jimena",
    "Tatiana",
    "Yorleny",
    "Marcela",
    "Adriana",
    "Lucía",
]
FIRST_NAMES_M = [
    "José",
    "Juan",
    "Luis",
    "Carlos",
    "Andrés",
    "Diego",
    "Daniel",
    "Jorge",
    "Esteban",
    "Alejandro",
    "Pablo",
    "Mauricio",
    "Ricardo",
    "Sebastián",
    "Gabriel",
    "Kevin",
    "Bryan",
    "Randall",
    "Marvin",
    "Fabián",
    "Óscar",
    "Allan",
    "Johnny",
    "Roberto",
]
LAST_NAMES = [
    "Rodríguez",
    "Vargas",
    "Jiménez",
    "Mora",
    "Rojas",
    "González",
    "Hernández",
    "Sánchez",
    "Castro",
    "Araya",
    "Solano",
    "Alvarado",
    "Chaves",
    "Ramírez",
    "Quesada",
    "Villalobos",
    "Salazar",
    "Brenes",
    "Campos",
    "Herrera",
    "Méndez",
    "Arias",
    "Zúñiga",
    "Calderón",
    "Murillo",
    "Fallas",
    "Ulate",
    "Cordero",
    "Segura",
    "Valverde",
    "Madrigal",
    "Montero",
    "Barboza",
    "Picado",
    "Badilla",
    "Umaña",
    "Vega",
    "Soto",
    "Esquivel",
    "Chacón",
]

MARITAL_STATUS = ["single", "married", "free_union", "divorced", "widowed"]
MARITAL_WEIGHTS = [0.42, 0.33, 0.13, 0.09, 0.03]

# occupation, sector, monthly income range in CRC (min, max),
# income volatility (std of month-to-month changes), self_employed flag, weight
OCCUPATIONS = [
    ("sales_clerk", "commerce", (380_000, 650_000), 0.05, False, 0.10),
    ("security_guard", "services", (400_000, 600_000), 0.04, False, 0.05),
    ("call_center_agent", "services", (450_000, 850_000), 0.05, False, 0.07),
    ("driver", "transport", (420_000, 900_000), 0.15, False, 0.06),
    ("construction_worker", "construction", (380_000, 700_000), 0.20, False, 0.06),
    ("farmer", "agriculture", (300_000, 750_000), 0.35, True, 0.05),
    ("teacher", "public", (750_000, 1_500_000), 0.03, False, 0.08),
    ("nurse", "health", (800_000, 1_600_000), 0.04, False, 0.05),
    ("public_employee", "public", (700_000, 1_900_000), 0.03, False, 0.08),
    ("accountant", "finance", (900_000, 1_900_000), 0.05, False, 0.05),
    ("software_developer", "technology", (1_200_000, 3_800_000), 0.06, False, 0.06),
    ("engineer", "technology", (1_300_000, 3_200_000), 0.05, False, 0.05),
    ("physician", "health", (2_500_000, 6_000_000), 0.08, False, 0.02),
    ("small_business_owner", "commerce", (500_000, 3_000_000), 0.30, True, 0.08),
    ("freelancer", "services", (450_000, 2_500_000), 0.35, True, 0.06),
    ("tourism_worker", "tourism", (420_000, 1_100_000), 0.25, False, 0.04),
    ("retired", "pension", (350_000, 1_400_000), 0.01, False, 0.04),
]

# Generic employer names used in salary deposit descriptions (invented).
EMPLOYERS = {
    "commerce": ["COMERCIAL LA ESQUINA SA", "DISTRIBUIDORA EL ROBLE", "TIENDAS AURORA"],
    "services": ["SERVICIOS INTEGRALES DEL VALLE", "CONTACTO GLOBAL CR", "VIGILANCIA ALFA"],
    "transport": ["TRANSPORTES DEL NORTE", "LOGISTICA RAPIDA CR"],
    "construction": ["CONSTRUCTORA PIEDRA AZUL", "OBRAS Y PROYECTOS TICOS"],
    "agriculture": ["VENTA COSECHA", "COOP AGRICOLA LOS LLANOS"],
    "public": ["GOBIERNO CENTRAL PLANILLA", "MUNICIPALIDAD PLANILLA"],
    "health": ["HOSPITAL REGIONAL PLANILLA", "CLINICA SANTA ELENA"],
    "finance": ["ASESORES CONTABLES MONTE", "GRUPO FINANCIERO SOL"],
    "technology": ["SOFTWARE CENTRAL CR", "DATAFORGE SOLUTIONS", "NUBE VERDE TECH"],
    "tourism": ["HOTEL BRISAS DEL PACIFICO", "TOURS VOLCAN AZUL"],
    "pension": ["PENSION PLANILLA MENSUAL"],
}

# ---------------------------------------------------------------------------
# Loan products
# product_id, product_type, currency, amount range, term range (months),
# annual rate range
# ---------------------------------------------------------------------------
PRODUCTS = [
    ("PRD-PER-CRC", "personal", "CRC", (500_000, 15_000_000), (12, 72), (0.14, 0.24)),
    ("PRD-VEH-CRC", "vehicle", "CRC", (6_000_000, 30_000_000), (36, 96), (0.09, 0.14)),
    ("PRD-VEH-USD", "vehicle", "USD", (12_000, 60_000), (36, 96), (0.07, 0.105)),
    ("PRD-MTG-CRC", "mortgage", "CRC", (25_000_000, 150_000_000), (180, 360), (0.08, 0.12)),
    ("PRD-MTG-USD", "mortgage", "USD", (50_000, 300_000), (180, 360), (0.065, 0.09)),
    ("PRD-CRD-CRC", "credit_card", "CRC", (300_000, 5_000_000), (24, 36), (0.32, 0.48)),
]
# Probability of each product *type* for a new loan.
PRODUCT_TYPE_WEIGHTS = {"personal": 0.42, "vehicle": 0.18, "mortgage": 0.12, "credit_card": 0.28}

# ---------------------------------------------------------------------------
# Expense categories (dim_expense_category). Code is the ML label.
# mean_share = typical size of ONE movement as a share of monthly income.
# ---------------------------------------------------------------------------
CATEGORIES = [
    # code, name_es, is_risky, base weight, mean_share
    ("food", "Alimentación", False, 0.30, 0.012),
    ("transport", "Transporte", False, 0.17, 0.008),
    ("housing", "Vivienda", False, 0.03, 0.12),
    ("utilities", "Servicios", False, 0.08, 0.02),
    ("health", "Salud", False, 0.05, 0.025),
    ("leisure", "Ocio", False, 0.15, 0.014),
    ("gambling", "Juegos de azar", True, 0.01, 0.015),
    ("debt_payments", "Pago de otras deudas", True, 0.03, 0.06),
    ("other", "Otros", False, 0.18, 0.015),
    ("income", "Ingresos", False, 0.0, 0.0),  # credits only
]
DEBIT_CATEGORIES = [c for c in CATEGORIES if c[0] != "income"]

# Description templates per category: (template, channel).
# {m} = merchant, {n} = person name (SINPE transfers).
MERCHANTS = {
    "food": [
        ("SUPER EL TREBOL {m}", "pos"),
        ("MINISUPER LA ESQUINA", "pos"),
        ("PANADERIA LA ESPIGA", "pos"),
        ("SODA DOÑA ROSA", "pos"),
        ("SUPERMERCADO BUEN PRECIO {m}", "pos"),
        ("FERIA DEL AGRICULTOR", "pos"),
        ("CARNICERIA EL NOVILLO", "pos"),
        ("APP COMIDA A DOMICILIO", "online"),
        ("RESTAURANTE EL FOGON", "pos"),
        ("BODEGA AHORRO TOTAL {m}", "pos"),
    ],
    "transport": [
        ("GASOLINERA LA SABANA", "pos"),
        ("SERVICENTRO EL CRUCE", "pos"),
        ("APP TRANSPORTE VIAJE", "online"),
        ("PEAJE RUTA 27", "pos"),
        ("PARQUEO CENTRAL", "pos"),
        ("TALLER MECANICO EL PISTON", "pos"),
        ("RECARGA TARJETA BUS", "online"),
    ],
    "housing": [
        ("PAGO ALQUILER {n}", "transfer"),
        ("CONDOMINIO CUOTA MANTENIMIENTO", "transfer"),
        ("FERRETERIA EL MARTILLO", "pos"),
        ("MUEBLERIA HOGAR FELIZ", "pos"),
    ],
    "utilities": [
        ("PAGO ELECTRICIDAD", "online"),
        ("PAGO AGUA ACUEDUCTO", "online"),
        ("PAGO INTERNET HOGAR", "online"),
        ("PAGO TELEFONIA MOVIL", "online"),
        ("PAGO CABLE TV", "online"),
    ],
    "health": [
        ("FARMACIA LA SALUD {m}", "pos"),
        ("CLINICA SANTA ELENA", "pos"),
        ("LABORATORIO CLINICO VIDA", "pos"),
        ("ODONTOLOGIA SONRISA", "pos"),
        ("OPTICA VISION CLARA", "pos"),
    ],
    "leisure": [
        ("CINE PLAZA ESTE", "pos"),
        ("STREAMING PLUS MENSUAL", "online"),
        ("BAR LA TERRAZA", "pos"),
        ("GIMNASIO FUERZA TOTAL", "pos"),
        ("TIENDA ROPA MODA URBANA", "pos"),
        ("TIENDA ONLINE INTERNACIONAL", "online"),
        ("HOTEL PLAYA DORADA", "pos"),
        ("VIDEOJUEGOS DIGITAL STORE", "online"),
    ],
    "gambling": [
        ("CASINO ESTRELLA DE ORO", "pos"),
        ("APUESTAS DEPORTIVAS ONLINE", "online"),
        ("LOTERIA Y CHANCES {m}", "pos"),
        ("BINGO SOLIDARIO", "pos"),
        ("TRAGAMONEDAS CLUB 7", "pos"),
    ],
    "debt_payments": [
        ("PAGO TARJETA OTRO BANCO", "transfer"),
        ("ABONO PRESTAMO COOPERATIVA", "transfer"),
        ("CUOTA FINANCIERA CREDIRAPIDO", "transfer"),
        ("PAGO CREDITO TIENDA ELECTRO", "transfer"),
        ("ABONO CASA DE EMPEÑO", "pos"),
    ],
    "other": [
        ("SINPE MOVIL A {n}", "transfer"),
        ("RETIRO CAJERO AUTOMATICO", "atm"),
        ("LIBRERIA EL SABER", "pos"),
        ("VETERINARIA PATITAS", "pos"),
        ("DONACION FUNDACION ESPERANZA", "online"),
        ("COMISION BANCARIA", "online"),
        ("TIENDA DE REGALOS ARCOIRIS", "pos"),
    ],
}
