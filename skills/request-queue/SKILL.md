---
name: request-queue
description: "Trigger: bug fixing, pedido nuevo mientras trabajo, cambio urgente, 'de paso', cola de pedidos, no te vayas por las ramas. Termina lo que estás haciendo antes de pasar al pedido siguiente; los pedidos nuevos entran en cola."
license: Apache-2.0
metadata:
  author: "Demiurgos"
  version: "1.0"
---

## Contrato de Activación

Activa cuando el Owner reporta un bug o pide un cambio **mientras hay trabajo en curso** (un fix, una feature, una verificación) y al ordenar varios pedidos seguidos.

No aplica para: preguntas o aclaraciones del pedido activo (se responden en el momento), una orden explícita del tipo "pará y hacé esto ahora", ni trabajo bloqueado esperando una decisión.

## Reglas duras

- El trabajo activo **no se abandona**: se termina (implementación + checks proporcionales) antes de empezar otro pedido.
- Un pedido nuevo recibido durante trabajo activo **entra a la cola**; no se ejecuta al recibirlo.
- Responde al pedido nuevo confirmando que quedó en cola y qué pedido está activo; luego seguí con el activo.
- El orden de la cola es el de llegada; nadie adelanta salvo pedido explícito del Owner.
- Si el pedido nuevo **bloquea** al activo (mismo archivo/contrato, rompe lo que estás haciendo), tratelo como parte del activo y dilo.
- Solo "esto ahora" / "dejá eso y hacé esto" del Owner cambia la prioridad.
- En trabajo con documento ODD (`odd/tasks/<feature>.md`), el ítem encolado se anota en `## Log`; en trabajo chico alcanza la lista en sesión.

## Tabla de decisión

| Situación | Acción |
|---|---|
| Pedido nuevo con trabajo activo | Confirmar + encolar; seguir activo |
| Aclaración o corrección del activo | Aplicar dentro del activo |
| Pedido nuevo bloquea el activo | Tratarlo como parte del activo |
| "Pará, hacé esto ahora" | Cambiar de tarea; el activo pasa a la cola |
| Activo terminado | Tomar el siguiente de la cola en orden |

## Pasos de ejecución

1. Decidí si el pedido pertenece al activo o es nuevo.
2. Si es nuevo: encolalo con título, alcance y evidencia; mostrá la cola en una línea (activo → siguientes).
3. Terminá el activo y reportá resultado, checks corridos y blockers.
4. Recién entonces tomá el siguiente de la cola y dale su ciclo completo.
5. Si el turno cierra con cola pendiente, nombrá el próximo ítem.

## Contrato de salida

- Al encolar: lista ordenada (activo → cola) con el pedido del Owner citado.
- Al cerrar cada ítem: resultado verificado, checks y próximo ítem.
- Nunca reportes como hecho un ítem que solo quedó encolado.

## Referencias

- `AGENTS.md` — reglas del proyecto y flujo ODD.
