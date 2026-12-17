#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CuproRuta · Recolección semanal de cable de cobre en Talca, optimizada
=======================================================================

Instalación (una sola vez, para el mapa):

    pip install tkintermapview


Precios de referencia al 26-nov-2026 (todos editables en el panel):
  dólar ≈ $1.032 · cobre LME US$5,46/lb ≈ $12.400/kg · diésel ≈ $1.380/L (estimado).
"""


import json
import math
import statistics
import threading
import tkinter as tk
import urllib.request
from tkinter import messagebox, ttk

try:
    import tkintermapview
    HAY_MAPA = True
except Exception:          # el programa funciona igual, solo sin pestaña de mapa
    tkintermapview = None
    HAY_MAPA = False

# ───────────────────────────── Paleta: cobre sobre verdín ─────────────────────────────
C = {
    "bg": "#0e1a1c",
    "panel": "#142528",
    "card": "#1b3236",
    "line": "#2c4b50",
    "text": "#f2ede4",
    "muted": "#8fb2ae",
    "copper": "#e08f4f",
    "green": "#4fd1b0",
    "red": "#ee6a4d",
    "amber": "#f2c14e",
}
FONT = "Segoe UI"

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

TALCA = (-35.4264, -71.6554)   # Plaza de Armas de Talca (bodega por defecto)
TILES_OSM = "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"

# Semana de ejemplo (rutas dentro de la ciudad). Se puede editar o reemplazar desde el mapa.
EJEMPLO = [
    {"dia": "Lunes", "dis": 28, "tiem": 5.0, "kg": 180},
    {"dia": "Martes", "dis": 22, "tiem": 4.0, "kg": 140},
    {"dia": "Miércoles", "dis": 35, "tiem": 6.0, "kg": 520},
    {"dia": "Jueves", "dis": 18, "tiem": 4.0, "kg": 6},
    {"dia": "Viernes", "dis": 30, "tiem": 5.0, "kg": 240},
    {"dia": "Sábado", "dis": 15, "tiem": 3.0, "kg": 90},
]

# Puntos de ejemplo alrededor del centro de Talca (desplazamientos en grados)
PUNTOS_EJEMPLO = [(0.006, -0.004, 45), (0.010, 0.006, 30), (-0.007, 0.009, 55),
                  (-0.012, -0.006, 25), (0.003, 0.014, 40), (-0.004, -0.013, 35),
                  (0.014, -0.002, 50)]

# (clave, etiqueta, valor inicial)
PARAMS = [
    ("Combustible y camión", [
        ("comb", "Comb: diésel ($/L)", "1380"),
        ("kmc", "Km.c: rendimiento (km/L)", "6"),
        ("hor_em", "Hor.Em: empleado ($/hora)", "4000"),
        ("cos_m", "Cos.M: mantención ($/km)", "120"),
    ]),
    ("Cobre y cables", [
        ("pcu", "Pcu: precio del cobre ($/kg)", "12400"),
        ("rcu", "Rcu / %Cu: proporción (%)", "60"),
        ("p_compra", "Ccompra: compra del cable ($/kg)", "4500"),
    ]),
    ("Volumen útil de carga", [
        ("largo", "Largo (m)", "2"),
        ("ancho", "Ancho (m)", "1,5"),
        ("alto", "Alto útil (m)", "1"),
        ("dens", "Densidad del cable (kg/m³)", "150"),
        ("carga_max", "Carga máxima (kg)", "1000"),
    ]),
]


# ───────────────────────────── Formato ─────────────────────────────
def clp(v):
    s = f"{abs(v):,.0f}".replace(",", ".")
    return ("-$" if v < 0 else "$") + s


def num(v, d=1):
    return f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def corto(v):
    a = abs(v)
    sg = "-" if v < 0 else ""
    if a >= 1_000_000:
        return f"{sg}${a / 1_000_000:.1f}M".replace(".", ",")
    if a >= 1_000:
        return f"{sg}${a / 1_000:.0f}k"
    return f"{sg}${a:.0f}"


def horas_txt(h):
    m = int(round(h * 60))
    return f"{m // 60} h {m % 60:02d} min"


# ───────────────────────────── Cálculo (las 3 fórmulas) ─────────────────────────────
def calcular_ruta(p, r):
    """p: parámetros globales (rcu en fracción 0-1). r: {'dis','tiem','kg'}."""
    # Ctransporte = combustible + empleado + mantención (numerador de Min)
    c_comb = (r["dis"] / p["kmc"]) * p["comb"]
    c_emp = r["tiem"] * p["hor_em"]
    c_mant = r["dis"] * p["cos_m"]
    transporte = c_comb + c_emp + c_mant

    # Fórmula 1: Min
    valor_kg = p["pcu"] * p["rcu"]
    min_kg = transporte / valor_kg

    # Fórmula 3: volumen útil y capacidad
    volumen = p["largo"] * p["ancho"] * p["alto"]
    cap_kg = min(volumen * p["dens"], p["carga_max"])
    kg = min(r["kg"], cap_kg)
    limitado = r["kg"] > cap_kg
    ocupacion = kg / cap_kg if cap_kg > 0 else 0

    # Fórmula 2: Ganancia
    ingreso = kg * p["rcu"] * p["pcu"]
    compra = kg * p["p_compra"]
    ganancia = ingreso - (compra + transporte)

    margen_kg = valor_kg - p["p_compra"]
    kg_equilibrio = transporte / margen_kg if margen_kg > 0 else float("inf")

    return {
        "transporte": transporte, "c_comb": c_comb, "c_emp": c_emp, "c_mant": c_mant,
        "min_kg": min_kg, "valor_kg": valor_kg, "volumen": volumen, "cap_kg": cap_kg,
        "kg": kg, "kg_pedido": r["kg"], "limitado": limitado, "ocupacion": ocupacion,
        "ingreso": ingreso, "compra": compra, "ganancia": ganancia,
        "kg_equilibrio": kg_equilibrio,
    }


# ───────────────────────────── Rutas (mapa) ─────────────────────────────
def haversine_km(a, b):
    r = 6371.0
    la1, lo1 = math.radians(a[0]), math.radians(a[1])
    la2, lo2 = math.radians(b[0]), math.radians(b[1])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _largo_tour(depot, pts, orden):
    pos = [depot] + [pts[i] for i in orden] + [depot]
    return sum(haversine_km(pos[i], pos[i + 1]) for i in range(len(pos) - 1))


def ruta_estimada(depot, pts, vel_kmh=25.0, parada_min=5.0, circuito=1.3):
    """Sin internet: vecino más cercano + mejora 2-opt, distancia en línea recta x circuito."""
    pend = list(range(len(pts)))
    orden, actual = [], depot
    while pend:
        j = min(pend, key=lambda k: haversine_km(actual, pts[k]))
        orden.append(j)
        pend.remove(j)
        actual = pts[j]
    mejora = True
    while mejora and len(orden) > 2:
        mejora = False
        for i in range(len(orden) - 1):
            for j in range(i + 1, len(orden)):
                nuevo = orden[:i] + orden[i:j + 1][::-1] + orden[j + 1:]
                if _largo_tour(depot, pts, nuevo) < _largo_tour(depot, pts, orden) - 1e-9:
                    orden, mejora = nuevo, True
    km = _largo_tour(depot, pts, orden) * circuito
    horas = km / max(vel_kmh, 1.0) + len(pts) * parada_min / 60.0
    camino = [depot] + [pts[i] for i in orden] + [depot]
    return {"orden": orden, "km": km, "horas": horas, "camino": camino, "fuente": "estimada"}


def parsear_osrm(data, n, parada_min=5.0):
    if data.get("code") != "Ok":
        raise ValueError("OSRM: " + str(data.get("code")))
    trip = data["trips"][0]
    wps = data["waypoints"]
    orden = sorted(range(1, n + 1), key=lambda i: wps[i]["waypoint_index"])
    orden = [i - 1 for i in orden]                      # índice 0 es la bodega
    camino = [(lat, lon) for lon, lat in trip["geometry"]["coordinates"]]
    km = trip["distance"] / 1000.0
    horas = trip["duration"] / 3600.0 + n * parada_min / 60.0
    return {"orden": orden, "km": km, "horas": horas, "camino": camino, "fuente": "calles"}


def ruta_osrm(depot, pts, parada_min=5.0):
    """Con internet: ruta óptima por calles reales (servicio público OSRM, ida y vuelta a la bodega)."""
    coords = [depot] + list(pts)
    cadena = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in coords)
    url = ("https://router.project-osrm.org/trip/v1/driving/" + cadena +
           "?roundtrip=true&source=first&geometries=geojson&overview=full")
    req = urllib.request.Request(url, headers={"User-Agent": "CuproRuta/1.0 (proyecto academico)"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return parsear_osrm(data, len(pts), parada_min)


# ───────────────────────────── Interfaz ─────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CuproRuta · recolección semanal de cobre en Talca")
        self.geometry("1380x860")
        self.minsize(1240, 800)
        self.configure(bg=C["bg"])

        self.rutas = [dict(r) for r in EJEMPLO]
        self.resultados = []
        self.vars = {}
        self._after_calc = None
        self._anim = None
        self._p = None

        # mapa
        self.mapa = None
        self.depot = TALCA
        self.puntos = []          # {"lat","lon","kg"}
        self.ruta = None          # resultado de la última ruta calculada
        self._ruta_pend = None
        self._calculando = False

        self._estilos()
        self._header()
        cuerpo = tk.Frame(self, bg=C["bg"])
        cuerpo.pack(fill="both", expand=True, padx=18, pady=(0, 16))
        cuerpo.columnconfigure(1, weight=1)
        cuerpo.rowconfigure(0, weight=1)
        self._panel_parametros(cuerpo)

        zona = tk.Frame(cuerpo, bg=C["bg"])
        zona.grid(row=0, column=1, sticky="nsew")
        zona.columnconfigure(0, weight=1)
        zona.rowconfigure(0, weight=1)
        self.pag_res = tk.Frame(zona, bg=C["bg"])
        self.pag_map = tk.Frame(zona, bg=C["bg"])
        for pg in (self.pag_res, self.pag_map):
            pg.grid(row=0, column=0, sticky="nsew")
        self._centro(self.pag_res)
        self._pagina_mapa(self.pag_map)

        self._cargar_formulario_vacio()
        self.recalcular()
        self._mostrar("res")

    # ── estilos ──
    def _estilos(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("Cu.Treeview", background=C["card"], fieldbackground=C["card"],
                     foreground=C["text"], rowheight=28, borderwidth=0, font=(FONT, 10))
        st.configure("Cu.Treeview.Heading", background=C["panel"], foreground=C["muted"],
                     font=(FONT, 9, "bold"), borderwidth=0, relief="flat", padding=(6, 7))
        st.map("Cu.Treeview", background=[("selected", C["line"])],
               foreground=[("selected", C["text"])])
        st.map("Cu.Treeview.Heading", background=[("active", C["panel"])])
        st.configure("Cu.TCombobox", fieldbackground=C["card"], background=C["line"],
                     foreground=C["text"], arrowcolor=C["copper"], bordercolor=C["line"],
                     lightcolor=C["line"], darkcolor=C["line"], selectbackground=C["card"],
                     selectforeground=C["text"])
        self.option_add("*TCombobox*Listbox.background", C["card"])
        self.option_add("*TCombobox*Listbox.foreground", C["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", C["copper"])

    # ── cabecera ──
    def _header(self):
        h = tk.Frame(self, bg=C["bg"])
        h.pack(fill="x", padx=18, pady=(16, 12))
        izq = tk.Frame(h, bg=C["bg"])
        izq.pack(side="left")
        tk.Label(izq, text="CuproRuta", font=(FONT, 26, "bold"), fg=C["copper"], bg=C["bg"]).pack(anchor="w")
        tk.Label(izq, text="Recolección semanal de cable de cobre en Talca · precios de referencia al 26-nov-2026",
                 font=(FONT, 11), fg=C["muted"], bg=C["bg"]).pack(anchor="w")

        # chips de precios (reflejan los parámetros)
        der = tk.Frame(h, bg=C["bg"])
        der.pack(side="right")
        self.chips = {}
        for clave, titulo in (("comb", "Diésel"), ("pcu", "Cobre")):
            c = tk.Frame(der, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
            c.pack(side="left", padx=(10, 0), ipadx=12, ipady=2)
            tk.Label(c, text=titulo, font=(FONT, 9), fg=C["muted"], bg=C["card"]).pack(anchor="w", padx=8, pady=(5, 0))
            lb = tk.Label(c, text="", font=(FONT, 16, "bold"), fg=C["text"], bg=C["card"])
            lb.pack(anchor="w", padx=8, pady=(0, 5))
            self.chips[clave] = lb

        # navegación
        nav = tk.Frame(h, bg=C["bg"])
        nav.pack(side="left", padx=44)
        self.nav = {}
        for clave, texto in (("res", "Resultados"), ("map", "Mapa de recolección")):
            b = tk.Button(nav, text=texto, command=lambda k=clave: self._mostrar(k),
                          font=(FONT, 11, "bold"), relief="flat", bd=0, cursor="hand2",
                          padx=18, pady=8, activebackground=C["copper"], activeforeground=C["bg"])
            b.pack(side="left", padx=(0, 8))
            self.nav[clave] = b

    def _mostrar(self, clave):
        (self.pag_res if clave == "res" else self.pag_map).tkraise()
        for k, b in self.nav.items():
            if k == clave:
                b.configure(bg=C["copper"], fg=C["bg"])
            else:
                b.configure(bg=C["card"], fg=C["text"])

    # ── panel izquierdo ──
    def _panel_parametros(self, padre):
        panel = tk.Frame(padre, bg=C["panel"], width=330, highlightthickness=1,
                         highlightbackground=C["line"])
        panel.grid(row=0, column=0, sticky="ns", padx=(0, 16))
        panel.grid_propagate(False)
        panel.columnconfigure(0, weight=1)

        r = 0
        for titulo, campos in PARAMS:
            self._seccion(panel, titulo, r)
            r += 1
            for clave, etiqueta, ini in campos:
                fila = tk.Frame(panel, bg=C["panel"])
                fila.grid(row=r, column=0, sticky="ew", padx=14, pady=2)
                r += 1
                tk.Label(fila, text=etiqueta, font=(FONT, 10), fg=C["text"], bg=C["panel"]).pack(side="left")
                self.vars[clave] = tk.StringVar(value=ini)
                self.vars[clave].trace_add("write", lambda *_: self._programar())
                self._entry(fila, self.vars[clave], 9).pack(side="right")

        self.lbl_cap = tk.Label(panel, text="", font=(FONT, 10), fg=C["muted"], bg=C["panel"],
                                justify="left", anchor="w", wraplength=290)
        self.lbl_cap.grid(row=r, column=0, sticky="ew", padx=14, pady=(12, 0))
        r += 1
        nota = ("Referencia 26-nov-2026: dólar ≈ $1.032, cobre LME US$5,46/lb, "
                "diésel ≈ $1.380/L (estimado). Compra del cable y costo del empleado son supuestos: ajústalos.")
        tk.Label(panel, text=nota, font=(FONT, 9), fg=C["muted"], bg=C["panel"], justify="left",
                 anchor="w", wraplength=290).grid(row=r, column=0, sticky="ew", padx=14, pady=(10, 0))

    def _seccion(self, padre, texto, fila):
        f = tk.Frame(padre, bg=C["panel"])
        f.grid(row=fila, column=0, sticky="ew", padx=14, pady=(14, 4))
        tk.Label(f, text=texto, font=(FONT, 11, "bold"), fg=C["copper"], bg=C["panel"]).pack(side="left")
        tk.Frame(f, bg=C["line"], height=1).pack(side="left", fill="x", expand=True, padx=(10, 0), pady=(3, 0))

    def _entry(self, padre, var, ancho=10):
        return tk.Entry(padre, textvariable=var, width=ancho, justify="right", font=(FONT, 10),
                        bg=C["card"], fg=C["text"], insertbackground=C["copper"], relief="flat",
                        highlightthickness=1, highlightbackground=C["line"], highlightcolor=C["copper"])

    def _boton(self, padre, texto, comando, color=None, fg=None):
        color = color or C["line"]
        fgc = fg or C["text"]
        b = tk.Button(padre, text=texto, command=comando, font=(FONT, 10, "bold"), relief="flat",
                      bd=0, bg=color, fg=fgc, activebackground=C["copper"],
                      activeforeground=C["bg"], cursor="hand2", padx=12, pady=6)
        b.bind("<Enter>", lambda e: b.configure(bg=C["copper"], fg=C["bg"]))
        b.bind("<Leave>", lambda e: b.configure(bg=color, fg=fgc))
        return b

    # ── página de resultados ──
    def _centro(self, centro):
        centro.columnconfigure(0, weight=1)
        centro.rowconfigure(1, weight=1)
        centro.rowconfigure(2, weight=1)

        kp = tk.Frame(centro, bg=C["bg"])
        kp.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        for i in range(4):
            kp.columnconfigure(i, weight=1, uniform="k")
        self.kpis = {}
        defs = [("gan", "Ganancia semanal optimizada"), ("rent", "Rutas rentables"),
                ("min", "Min medio (equilibrio de transporte)"), ("ocup", "Ocupación media del camión")]
        for i, (k, t) in enumerate(defs):
            c = tk.Frame(kp, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 10, 0), ipady=8)
            tk.Label(c, text=t, font=(FONT, 9), fg=C["muted"], bg=C["card"]).pack(anchor="w", padx=14, pady=(8, 0))
            v = tk.Label(c, text="–", font=(FONT, 22, "bold"), fg=C["text"], bg=C["card"])
            v.pack(anchor="w", padx=14)
            self.kpis[k] = v

        marco = tk.Frame(centro, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
        marco.grid(row=1, column=0, sticky="nsew", pady=(0, 12))
        tk.Label(marco, text="Ganancia por ruta", font=(FONT, 11, "bold"), fg=C["text"],
                 bg=C["card"]).pack(anchor="w", padx=14, pady=(10, 0))
        self.chart = tk.Canvas(marco, bg=C["card"], highlightthickness=0, height=190)
        self.chart.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.chart.bind("<Configure>", lambda e: self._dibujar_grafico(1.0))

        tabla = tk.Frame(centro, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
        tabla.grid(row=2, column=0, sticky="nsew", pady=(0, 12))
        cols = ("dia", "dis", "tiem", "kg", "costo", "min", "gan", "ocup", "dec")
        enc = ("Día", "Dist. (km)", "Horas", "Kg", "Costo ruta", "Min (kg)", "Ganancia", "Ocupación", "Decisión")
        anch = (100, 80, 60, 80, 110, 80, 120, 90, 190)
        self.tree = ttk.Treeview(tabla, columns=cols, show="headings", style="Cu.Treeview",
                                 selectmode="browse", height=6)
        for c, e, a in zip(cols, enc, anch):
            self.tree.heading(c, text=e)
            self.tree.column(c, width=a, anchor="w" if c in ("dia", "dec") else "e")
        self.tree.tag_configure("ok", foreground=C["text"])
        self.tree.tag_configure("mal", foreground="#f3a392")
        self.tree.pack(fill="both", expand=True, padx=4, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self._al_seleccionar)

        form = tk.Frame(centro, bg=C["bg"])
        form.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        self.f_dia = tk.StringVar(value=DIAS[0])
        self.f_dis = tk.StringVar()
        self.f_tiem = tk.StringVar()
        self.f_kg = tk.StringVar()
        for txt, widget in (
            ("Día", ttk.Combobox(form, textvariable=self.f_dia, values=DIAS, state="readonly",
                                 width=11, style="Cu.TCombobox")),
            ("Distancia (km)", self._entry(form, self.f_dis, 8)),
            ("Horas de ruta", self._entry(form, self.f_tiem, 8)),
            ("Kg estimados", self._entry(form, self.f_kg, 8)),
        ):
            tk.Label(form, text=txt, font=(FONT, 9), fg=C["muted"], bg=C["bg"]).pack(side="left", padx=(0, 5))
            widget.pack(side="left", padx=(0, 12))
        self._boton(form, "Agregar", self._agregar, C["copper"], C["bg"]).pack(side="left", padx=(0, 6))
        self._boton(form, "Actualizar", self._actualizar).pack(side="left", padx=(0, 6))
        self._boton(form, "Eliminar", self._eliminar).pack(side="left", padx=(0, 6))
        self._boton(form, "Ordenar por ganancia", self._ordenar).pack(side="right")
        self._boton(form, "Semana de ejemplo", self._restablecer).pack(side="right", padx=(0, 6))

        rec = tk.Frame(centro, bg=C["panel"], highlightthickness=1, highlightbackground=C["copper"])
        rec.grid(row=4, column=0, sticky="ew")
        tk.Label(rec, text="Recomendación", font=(FONT, 10, "bold"), fg=C["copper"],
                 bg=C["panel"]).pack(anchor="w", padx=14, pady=(8, 0))
        self.lbl_rec = tk.Label(rec, text="", font=(FONT, 10), fg=C["text"], bg=C["panel"],
                                justify="left", anchor="w", wraplength=900)
        self.lbl_rec.pack(fill="x", padx=14, pady=(2, 10))
        rec.bind("<Configure>", lambda e: self.lbl_rec.configure(wraplength=max(300, e.width - 30)))

    # ── página del mapa ──
    def _pagina_mapa(self, pag):
        pag.columnconfigure(0, weight=1)
        pag.columnconfigure(1, minsize=330)
        pag.rowconfigure(0, weight=1)

        marco = tk.Frame(pag, bg=C["card"], highlightthickness=1, highlightbackground=C["line"])
        marco.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        if HAY_MAPA:
            self.mapa = tkintermapview.TkinterMapView(marco, corner_radius=0)
            self.mapa.pack(fill="both", expand=True)
            try:
                self.mapa.set_tile_server(TILES_OSM, max_zoom=19)
            except Exception:
                pass
            self.mapa.set_position(TALCA[0], TALCA[1])
            self.mapa.set_zoom(14)
            self.mapa.add_left_click_map_command(self._map_click)
            self.mapa.add_right_click_menu_command(label="Agregar punto de recolección aquí",
                                                   command=self._map_click, pass_coords=True)
            self.mapa.add_right_click_menu_command(label="Fijar la bodega (inicio y fin) aquí",
                                                   command=self._fijar_bodega, pass_coords=True)
        else:
            tk.Label(marco, text="Para ver el mapa de Talca instala la librería:\n\n"
                                 "pip install tkintermapview\n\ny vuelve a abrir el programa.",
                     font=(FONT, 13), fg=C["muted"], bg=C["card"], justify="center").pack(expand=True)

        lado = tk.Frame(pag, bg=C["panel"], highlightthickness=1, highlightbackground=C["line"])
        lado.grid(row=0, column=1, sticky="nsew")
        tk.Label(lado, text="Puntos de recolección", font=(FONT, 13, "bold"), fg=C["copper"],
                 bg=C["panel"]).pack(anchor="w", padx=14, pady=(12, 0))
        tk.Label(lado, text="Clic en el mapa agrega un punto. Clic derecho permite fijar la bodega "
                            "(donde parte y termina el camión).",
                 font=(FONT, 9), fg=C["muted"], bg=C["panel"], justify="left", anchor="w",
                 wraplength=300).pack(fill="x", padx=14, pady=(2, 8))

        self.tree_pts = ttk.Treeview(lado, columns=("orden", "ubic", "kg"), show="headings",
                                     style="Cu.Treeview", selectmode="browse", height=8)
        for c, e, a, an in (("orden", "Orden", 55, "center"), ("ubic", "Ubicación", 170, "w"),
                            ("kg", "Kg", 55, "e")):
            self.tree_pts.heading(c, text=e)
            self.tree_pts.column(c, width=a, anchor=an)
        self.tree_pts.pack(fill="x", padx=12)

        self.m_kg = tk.StringVar(value="40")
        self.m_parada = tk.StringVar(value="5")
        self.m_vel = tk.StringVar(value="25")
        for txt, var in (("Kg por punto nuevo", self.m_kg), ("Minutos por parada", self.m_parada),
                         ("Km/h (si no hay internet)", self.m_vel)):
            f = tk.Frame(lado, bg=C["panel"])
            f.pack(fill="x", padx=14, pady=2)
            tk.Label(f, text=txt, font=(FONT, 10), fg=C["text"], bg=C["panel"]).pack(side="left")
            self._entry(f, var, 7).pack(side="right")

        fb = tk.Frame(lado, bg=C["panel"])
        fb.pack(fill="x", padx=14, pady=(10, 0))
        self._boton(fb, "Calcular ruta óptima", self._calcular_ruta, C["copper"], C["bg"]).pack(fill="x")
        fb2 = tk.Frame(lado, bg=C["panel"])
        fb2.pack(fill="x", padx=14, pady=(6, 0))
        self._boton(fb2, "Puntos de ejemplo", self._ejemplo).pack(side="left", padx=(0, 6))
        self._boton(fb2, "Quitar", self._quitar_punto).pack(side="left", padx=(0, 6))
        self._boton(fb2, "Limpiar", self._limpiar_puntos).pack(side="left")

        self.lbl_ruta = tk.Label(lado, text="Marca puntos y calcula la ruta.", font=(FONT, 11, "bold"),
                                 fg=C["muted"], bg=C["panel"], justify="left", anchor="w", wraplength=300)
        self.lbl_ruta.pack(fill="x", padx=14, pady=(14, 0))

        fe = tk.Frame(lado, bg=C["panel"])
        fe.pack(fill="x", padx=14, pady=(12, 0))
        tk.Label(fe, text="Asignar al día", font=(FONT, 10), fg=C["text"], bg=C["panel"]).pack(side="left")
        self.m_dia = tk.StringVar(value=DIAS[0])
        ttk.Combobox(fe, textvariable=self.m_dia, values=DIAS, state="readonly", width=12,
                     style="Cu.TCombobox").pack(side="right")
        fe2 = tk.Frame(lado, bg=C["panel"])
        fe2.pack(fill="x", padx=14, pady=(8, 14))
        self._boton(fe2, "Enviar a la semana", self._enviar_semana, C["green"], C["bg"]).pack(fill="x")

        self._dibujar_mapa()

    # ── lógica del mapa ──
    @staticmethod
    def _num_var(var, defecto):
        try:
            return float(var.get().strip().replace(",", "."))
        except ValueError:
            return defecto

    def _invalidar_ruta(self):
        self.ruta = None
        self.lbl_ruta.configure(text="Marca puntos y calcula la ruta.", fg=C["muted"])

    def _map_click(self, coords):
        kg = max(0.0, self._num_var(self.m_kg, 40.0))
        self.puntos.append({"lat": coords[0], "lon": coords[1], "kg": kg})
        self._invalidar_ruta()
        self._refrescar_puntos()
        self._dibujar_mapa()

    def _fijar_bodega(self, coords):
        self.depot = (coords[0], coords[1])
        self._invalidar_ruta()
        self._refrescar_puntos()
        self._dibujar_mapa()

    def _ejemplo(self):
        for dlat, dlon, kg in PUNTOS_EJEMPLO:
            self.puntos.append({"lat": TALCA[0] + dlat, "lon": TALCA[1] + dlon, "kg": float(kg)})
        self._invalidar_ruta()
        self._refrescar_puntos()
        self._dibujar_mapa()

    def _quitar_punto(self):
        sel = self.tree_pts.selection()
        if sel:
            del self.puntos[int(sel[0])]
            self._invalidar_ruta()
            self._refrescar_puntos()
            self._dibujar_mapa()

    def _limpiar_puntos(self):
        self.puntos = []
        self._invalidar_ruta()
        self._refrescar_puntos()
        self._dibujar_mapa()

    def _refrescar_puntos(self):
        orden = {}
        if self.ruta:
            for pos, idx in enumerate(self.ruta["orden"], 1):
                orden[idx] = pos
        self.tree_pts.delete(*self.tree_pts.get_children())
        for i, p in enumerate(self.puntos):
            self.tree_pts.insert("", "end", iid=str(i),
                                 values=(orden.get(i, "–"), f"{p['lat']:.4f}, {p['lon']:.4f}",
                                         num(p["kg"], 0)))

    def _dibujar_mapa(self):
        if not self.mapa:
            return
        try:
            self.mapa.delete_all_marker()
            self.mapa.delete_all_path()
            self.mapa.set_marker(self.depot[0], self.depot[1], text="Bodega", text_color=C["bg"],
                                 marker_color_circle=C["copper"], marker_color_outside="#8a4a1c")
            orden = {}
            if self.ruta:
                for pos, idx in enumerate(self.ruta["orden"], 1):
                    orden[idx] = pos
            for i, p in enumerate(self.puntos):
                n = orden.get(i, i + 1)
                self.mapa.set_marker(p["lat"], p["lon"], text=f"{n} · {p['kg']:.0f} kg",
                                     text_color=C["bg"], marker_color_circle=C["green"],
                                     marker_color_outside="#2a8f78")
            if self.ruta and self.ruta.get("camino"):
                self.mapa.set_path(self.ruta["camino"], color=C["copper"], width=5)
        except Exception:
            pass

    def _calcular_ruta(self):
        if self._calculando:
            return
        if not self.puntos:
            messagebox.showinfo("Ruta", "Agrega al menos un punto de recolección en el mapa "
                                        "(o usa «Puntos de ejemplo»).")
            return
        parada = max(0.0, self._num_var(self.m_parada, 5.0))
        vel = max(1.0, self._num_var(self.m_vel, 25.0))
        depot = self.depot
        pts = [(p["lat"], p["lon"]) for p in self.puntos]
        self._kg_calculo = sum(p["kg"] for p in self.puntos)
        self._ruta_pend = None
        self._calculando = True
        self.lbl_ruta.configure(text="Calculando ruta…", fg=C["amber"])

        def trabajo():
            try:
                res = ruta_osrm(depot, pts, parada)
            except Exception:
                res = ruta_estimada(depot, pts, vel, parada)
            self._ruta_pend = res

        threading.Thread(target=trabajo, daemon=True).start()
        self.after(200, self._esperar_ruta)

    def _esperar_ruta(self):
        if self._ruta_pend is None:
            self.after(200, self._esperar_ruta)
            return
        res, self._ruta_pend = self._ruta_pend, None
        self._calculando = False
        res["kg"] = self._kg_calculo
        self.ruta = res
        self._refrescar_puntos()
        self._dibujar_mapa()
        fuente = ("Ruta por calles reales (OSRM)" if res["fuente"] == "calles"
                  else "Estimada en línea recta x 1,3 (sin conexión al servicio de rutas)")
        self.lbl_ruta.configure(
            text=f"{num(res['km'], 1)} km · {horas_txt(res['horas'])}\n"
                 f"{len(res['orden'])} puntos · {num(res['kg'], 0)} kg\n{fuente}",
            fg=C["green"])
        if self.mapa:
            try:
                lats = [self.depot[0]] + [p["lat"] for p in self.puntos]
                lons = [self.depot[1]] + [p["lon"] for p in self.puntos]
                m = 0.003
                self.mapa.fit_bounding_box((max(lats) + m, min(lons) - m), (min(lats) - m, max(lons) + m))
            except Exception:
                pass

    def _enviar_semana(self):
        if not self.ruta:
            messagebox.showinfo("Enviar a la semana", "Primero calcula la ruta óptima.")
            return
        r = {"dia": self.m_dia.get(), "dis": round(self.ruta["km"], 1),
             "tiem": round(self.ruta["horas"], 2), "kg": float(self.ruta["kg"])}
        for i, x in enumerate(self.rutas):
            if x["dia"] == r["dia"]:
                self.rutas[i] = r
                break
        else:
            self.rutas.append(r)
        self.rutas.sort(key=lambda x: DIAS.index(x["dia"]) if x["dia"] in DIAS else 99)
        self.recalcular()
        self._mostrar("res")

    # ── lectura de parámetros ──
    def _leer_parametros(self):
        p = {}
        for k, v in self.vars.items():
            try:
                p[k] = float(v.get().strip().replace(",", "."))
            except ValueError:
                return None
        p["rcu"] /= 100.0
        if (p["kmc"] <= 0 or p["dens"] <= 0 or p["pcu"] <= 0 or p["rcu"] <= 0
                or p["carga_max"] <= 0 or p["largo"] <= 0 or p["ancho"] <= 0 or p["alto"] <= 0):
            return None
        return p

    def _programar(self):
        if self._after_calc:
            self.after_cancel(self._after_calc)
        self._after_calc = self.after(160, self.recalcular)

    # ── recálculo y pantalla ──
    def recalcular(self):
        self._after_calc = None
        p = self._leer_parametros()
        if p is None:
            self.lbl_rec.configure(text="Revisa los parámetros: todos deben ser números y los de rendimiento, "
                                        "precio, proporción, densidad y medidas deben ser mayores que cero.",
                                   fg=C["amber"])
            return
        self.lbl_rec.configure(fg=C["text"])
        self.resultados = [calcular_ruta(p, r) for r in self.rutas]
        self._p = p
        self.chips["comb"].configure(text=f"{clp(p['comb'])}/L")
        self.chips["pcu"].configure(text=f"{clp(p['pcu'])}/kg")

        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for i, (r, x) in enumerate(zip(self.rutas, self.resultados)):
            if x["ganancia"] > 0:
                dec = "✔ Operar" + (" (carga limitada)" if x["limitado"] else "")
            else:
                dec = "✖ Omitir o reprogramar"
            kg_txt = num(x["kg"], 0) + ("*" if x["limitado"] else "")
            self.tree.insert("", "end", iid=str(i), tags=("ok" if x["ganancia"] > 0 else "mal",),
                             values=(r["dia"], num(r["dis"], 1), num(r["tiem"], 1), kg_txt,
                                     clp(x["transporte"]), num(x["min_kg"], 1), clp(x["ganancia"]),
                                     f"{x['ocupacion'] * 100:.0f}%", dec))
        if sel and sel[0] in self.tree.get_children():
            self.tree.selection_set(sel[0])

        self._actualizar_kpis()
        self._recomendar()
        vol = p["largo"] * p["ancho"] * p["alto"]
        cap = min(vol * p["dens"], p["carga_max"])
        limite = "por carga máxima" if p["carga_max"] <= vol * p["dens"] else "por volumen"
        self.lbl_cap.configure(text=f"Volumen útil de carga: {num(vol, 2)} m³\n"
                                    f"Capacidad real: {num(cap, 0)} kg (limita {limite})")
        self._animar_grafico()

    def _actualizar_kpis(self):
        res = self.resultados
        if not res:
            for v in self.kpis.values():
                v.configure(text="–", fg=C["text"])
            return
        viables = [x for x in res if x["ganancia"] > 0]
        total = sum(x["ganancia"] for x in viables)
        self.kpis["gan"].configure(text=clp(total), fg=C["green"] if total > 0 else C["red"])
        self.kpis["rent"].configure(text=f"{len(viables)} de {len(res)}",
                                    fg=C["green"] if len(viables) == len(res) else C["amber"])
        self.kpis["min"].configure(text=f"{num(statistics.mean(x['min_kg'] for x in res), 1)} kg", fg=C["text"])
        oc = statistics.mean(x["ocupacion"] for x in res) * 100
        self.kpis["ocup"].configure(text=f"{oc:.0f}%", fg=C["amber"] if oc > 85 else C["text"])

    def _recomendar(self):
        res = self.resultados
        if not res:
            self.lbl_rec.configure(text="Agrega rutas para ver la recomendación.")
            return
        total_all = sum(x["ganancia"] for x in res)
        total_op = sum(x["ganancia"] for x in res if x["ganancia"] > 0)
        mejor = max(range(len(res)), key=lambda i: res[i]["ganancia"])
        partes = [f"Recorriendo solo las rutas rentables la semana deja {clp(total_op)}; "
                  f"recorrer todas dejaría {clp(total_all)} (optimizar suma {clp(total_op - total_all)}). "
                  f"La mejor ruta es la del {self.rutas[mejor]['dia']} ({clp(res[mejor]['ganancia'])})."]
        for r, x in zip(self.rutas, res):
            if x["ganancia"] <= 0:
                if x["kg_equilibrio"] == float("inf"):
                    partes.append(f"{r['dia']}: el cable no deja margen ni siquiera sin transporte; "
                                  f"sube el precio del cobre o baja el de compra.")
                elif x["kg_equilibrio"] > x["cap_kg"]:
                    partes.append(f"{r['dia']}: necesitaría {num(x['kg_equilibrio'], 0)} kg y el camión carga "
                                  f"{num(x['cap_kg'], 0)} kg; acorta la ruta o júntala con otra.")
                else:
                    partes.append(f"{r['dia']}: omítela o reprográmala; necesita al menos "
                                  f"{num(x['kg_equilibrio'], 0)} kg para no perder (hoy {num(x['kg_pedido'], 0)} kg).")
        if any(x["limitado"] for x in res):
            partes.append("* Hay rutas con más cable que capacidad: se cuenta solo lo que cabe en el camión.")
        self.lbl_rec.configure(text="\n".join(partes))

    # ── gráfico ──
    def _animar_grafico(self):
        if self._anim:
            self.after_cancel(self._anim)
        pasos = 14

        def paso(i=0):
            t = 1 - (1 - (i + 1) / pasos) ** 3
            self._dibujar_grafico(t)
            if i + 1 < pasos:
                self._anim = self.after(22, lambda: paso(i + 1))
            else:
                self._anim = None
        paso()

    def _dibujar_grafico(self, t=1.0):
        cv = self.chart
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        res = self.resultados
        if not res or w < 120 or h < 80:
            return
        pl, pr, pt, pb = 64, 18, 22, 28
        vals = [x["ganancia"] for x in res]
        vmax, vmin = max(max(vals), 0), min(min(vals), 0)
        if vmax == vmin:
            vmax = 1
        span = vmax - vmin

        def y(v):
            return pt + (vmax - v) / span * (h - pt - pb)

        for i in range(5):
            v = vmin + span * i / 4
            yy = y(v)
            cv.create_line(pl, yy, w - pr, yy, fill=C["line"], dash=(2, 5))
            cv.create_text(pl - 8, yy, text=corto(v), anchor="e", fill=C["muted"], font=(FONT, 8))
        y0 = y(0)
        cv.create_line(pl, y0, w - pr, y0, fill=C["muted"])

        n = len(res)
        slot = (w - pl - pr) / n
        bw = min(slot * 0.55, 74)
        for i, (r, x) in enumerate(zip(self.rutas, res)):
            cx = pl + slot * (i + 0.5)
            col = C["green"] if x["ganancia"] > 0 else C["red"]
            yt = y(x["ganancia"] * t)
            cv.create_rectangle(cx - bw / 2, min(yt, y0), cx + bw / 2, max(yt, y0), fill=col, outline="")
            if t > 0.97:
                ty = yt - 10 if x["ganancia"] >= 0 else yt + 10
                cv.create_text(cx, ty, text=corto(x["ganancia"]), fill=C["text"], font=(FONT, 9, "bold"))
            cv.create_text(cx, h - pb + 14, text=r["dia"][:3], fill=C["muted"], font=(FONT, 9))

    # ── edición de rutas ──
    def _leer_formulario(self):
        try:
            dis = float(self.f_dis.get().replace(",", "."))
            tiem = float(self.f_tiem.get().replace(",", "."))
            kg = float(self.f_kg.get().replace(",", "."))
            if dis <= 0 or tiem < 0 or kg < 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Datos de la ruta", "Distancia, horas y kg deben ser números válidos "
                                                       "(distancia mayor que cero).")
            return None
        return {"dia": self.f_dia.get(), "dis": dis, "tiem": tiem, "kg": kg}

    def _cargar_formulario_vacio(self):
        self.f_dis.set("25")
        self.f_tiem.set("4")
        self.f_kg.set("200")

    def _agregar(self):
        r = self._leer_formulario()
        if r:
            self.rutas.append(r)
            self.recalcular()

    def _actualizar(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Actualizar ruta", "Elige una ruta de la tabla primero.")
            return
        r = self._leer_formulario()
        if r:
            self.rutas[int(sel[0])] = r
            self.recalcular()

    def _eliminar(self):
        sel = self.tree.selection()
        if sel:
            del self.rutas[int(sel[0])]
            self.recalcular()

    def _ordenar(self):
        if self.resultados:
            orden = sorted(range(len(self.rutas)), key=lambda i: -self.resultados[i]["ganancia"])
            self.rutas = [self.rutas[i] for i in orden]
            self.recalcular()

    def _restablecer(self):
        self.rutas = [dict(r) for r in EJEMPLO]
        self.recalcular()

    def _al_seleccionar(self, _e=None):
        sel = self.tree.selection()
        if sel:
            r = self.rutas[int(sel[0])]
            self.f_dia.set(r["dia"])
            self.f_dis.set(str(r["dis"]).replace(".", ","))
            self.f_tiem.set(str(r["tiem"]).replace(".", ","))
            self.f_kg.set(f"{r['kg']:.0f}")


if __name__ == "__main__":
    App().mainloop()
