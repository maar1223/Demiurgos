/**
 * Wiki home (`/wiki`) — same world-picker surface as `/taller-mundo`
 * (frontend-hygiene S8). `WorldWorkshop` owns the heading, intro, world
 * cards, active-world redirect and setting the active world on selection;
 * this route re-exports it so the two entry points cannot drift again.
 */
export { default } from "./WorldWorkshop";
