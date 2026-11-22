# -*- coding: utf-8 -*-
"""Server-pinned method rules for the guided character questionnaire (S9).

The v1.4 methodology names the sheet's fields but carries no rule for most of
them, so the bounded contract projection can never reach a field-specific
formula. The Owner's legacy character skill (``skills/crear_personaje.md``,
Apéndices A–G) does carry them; this module keeps those rules in ONE place,
world-agnostic, ready for a field brief.

Rules:
- Only the universal derivation formulas and canonical-name lists live here.
  World-specific catalogs (nations, Stal powers, professions, plots with a
  world "twist") stay in the world lore: the questionnaire is world-agnostic.
- A rule is injected ONLY while its own field is asked (``Field.reference``),
  never in the methodology projection, so the per-turn prompt stays bounded.
- Content is copied faithfully from the legacy skill; the seven axes, the 49
  archetypes and the canonical lists are the source of truth the Owner
  remembers. Never invent a name outside a canonical list.
- Every rule is bounded by the field brief (1200 chars at the injection site).
"""

from __future__ import annotations

# --- Arquetipo 7x7 (Apéndice B) -------------------------------------------

ARCHETYPE_7X7 = (
    "Arquetipo 7x7: el nombre sale de cruzar DOS ejes de siete — ¿Qué busca? "
    "(fila) × ¿Cómo lo consigue? (columna). Los siete ejes, en este orden: "
    "Innovación, Pasión, Poder, Prestigio, Confianza, Mística, Alerta.\n"
    "Tabla canónica (fila = qué busca; columnas en el mismo orden):\n"
    "- Innovación: Anarquista · Estrella Rock · Inconforme · Pionero · Artesano · Provocador · Chispa\n"
    "- Pasión: Catalizador · Dramático · Loco · Talentoso · Amado · Intriga · Orquestador\n"
    "- Poder: Agente Cambio · Capitán · Agresor · Maestro · Guardián · Mente Maestra · Defensor\n"
    "- Prestigio: Vanguardista · Conocedor · Vencedor · Imperial · Inversión Segura · Arquitecto · Erudito\n"
    "- Confianza: Evolucionario · Auténtico · Serio · Diplomático · Viejo Soldado · Ancla · Buen Ciudadano\n"
    "- Mística: Arma Secreta · Sutil · Fuerza Oculta · Soldado Real · Sabio · Candado · Arquero\n"
    "- Alerta: Compositor · Coordinador · Experto · Director · Mediador · Detective · Controlador\n"
    "Elegí el cruce que mejor describa al personaje y usá SOLO el nombre canónico "
    "de la tabla; nunca inventes uno fuera de ella. Guardá el valor como "
    "\"Nombre (Busca: <eje>, Lo consigue: <eje>)\"."
)

# --- Eneatipo y subtipo (P5 y P7) -----------------------------------------

ENEATIPO = (
    "Eneatipo (1-9): se deriva de la CONDUCTA, no de la autoimagen ni de lo que "
    "el personaje dice de sí mismo. Pasión de cada tipo (su motor inconsciente): "
    "1 Perfeccionista–Ira; 2 Ayudador–Orgullo; 3 Triunfador–Vanidad; "
    "4 Individualista–Envidia; 5 Observador–Avaricia; 6 Leal–Miedo; "
    "7 Entusiasta–Gula; 8 Desafiante–Lujuria; 9 Pacificador–Pereza. "
    "El poder concreto de cada tipo lo fija el canon del mundo: usá el lore y "
    "nunca inventes uno."
)

SUBTIPO = (
    "Subtipo: cómo se expresa el Eneatipo, según tres instintos — Conservación "
    "(seguridad, entorno, recursos), Social (grupo, estatus, pertenencia), "
    "Sexual/Transmisor (vínculo íntimo, intensidad). Cada tipo lo vive distinto: "
    "1 mejora su entorno · critica sistemas · perfecciona vínculos; "
    "2 ser especial · reconocimiento · encanto; "
    "3 seguridad material · prestigio · ser deseado; "
    "4 autocomparación · validación grupal · autoafirmación; "
    "5 aislamiento · grupos intelectuales · selectividad extrema; "
    "6 bienestar personal · pertenencia · cercanía; "
    "7 comodidad · causas sociales · seducción; "
    "8 territorialidad · justicia propia · dominio; "
    "9 indulgencia · sacrificio grupal · fusión con otro. "
    "Elegí el que explique la conducta ya descrita y decí en una frase qué gana "
    "el personaje con él."
)

# --- Alineamiento (Apéndice A) --------------------------------------------

ALINEAMIENTO = (
    "Alineamiento: 25 nombres canónicos = Legal/Social/Neutral/Rebelde/Caótico × "
    "Benigno/Moral/Neutral/Mezquino/Maligno. No se decide por lo que el personaje "
    "cree de sí mismo: se deriva de la conducta. Inicial = cómo se lo lee al "
    "empezar; revelado = cómo es en el fondo cuando lo presionan. Usá solo esos "
    "nombres; nunca inventes una combinación fuera de la lista."
)

# --- Miedo arquetípico (Apéndice G) ---------------------------------------

MIEDO = (
    "Miedos arquetípicos (12), en tres grupos: existenciales — Extinción/Muerte, "
    "Soledad/Abandono, Pérdida de identidad, Destino; sociales — "
    "Juicio/Vergüenza, Traición, Insignificancia, Rechazo; "
    "tecnológicos/místicos — Desconexión, Control/Esclavitud, Corrupción, Abismo. "
    "Elegí el que mejor explique su conducta y bajalo a una frase concreta y "
    "personal; el canon del mundo decide cómo se manifiesta."
)

# --- Conflicto (P14) -------------------------------------------------------

CONFLICTO = (
    "Conflicto: elegí UN tipo canónico y decilo con la situación concreta del "
    "personaje. Tipos: Individuo vs Individuo, vs Sociedad, vs Naturaleza, "
    "vs Sí Mismo, vs Destino, vs Religión/Ideología, vs Prejuicios, "
    "vs Tecnología, Bien vs Mal, Rechazo por la Diferencia, Viaje de "
    "Autodescubrimiento, Salvar algo Preciado, Vencer el Pasado. "
    "Interno: Sí Mismo, Destino, Prejuicios propios, Autodescubrimiento, "
    "Vencer el Pasado. Externo: los demás. Cada campo pide uno y distinto."
)

INTERNO = (
    "Este campo pide el conflicto INTERNO: el que parte al personaje por dentro. "
    "Tipos internos canónicos: Individuo vs Sí Mismo, vs Destino, vs Prejuicios "
    "propios, Viaje de Autodescubrimiento, Vencer el Pasado. Decilo como una "
    "tensión concreta de su conducta, no como un tema abstracto."
)

EXTERNO = (
    "Este campo pide el conflicto EXTERNO: la fuerza del mundo que se le opone. "
    "Tipos externos canónicos: vs Individuo, vs Sociedad, vs Naturaleza, "
    "vs Religión/Ideología, vs Tecnología, Bien vs Mal, Rechazo por la "
    "Diferencia, Salvar algo Preciado. Nombrá la fuerza y qué le exige."
)

# --- Fortalezas y debilidades (salida Principal) --------------------------

FORTALEZAS_DEBILIDADES = (
    "Fortalezas y debilidades son OPERATIVAS (capacidad), no morales: las morales "
    "son Virtudes y Defectos. Se derivan del Eneatipo + Arquetipo: cada fortaleza "
    "es una capacidad que ambos explican; cada debilidad suele ser la cara opuesta "
    "de una fortaleza ya fijada (el mismo rasgo cuando cuesta). Sin adjetivos "
    "sueltos: cada una debe servir o costar algo concreto en la historia."
)

# --- Arco (salida Principal / mini-arco Secundario) -----------------------

ARCO = (
    "Arco: evolución derivada del Eneatipo + Alineamiento + Miedo. No es una "
    "lista de sucesos: proponé el cambio de estado (de dónde a dónde) que nace "
    "de la tensión entre lo que teme y lo que su tipo evita. Los actos son "
    "consecuencias de ese cambio, no escenas sueltas."
)
