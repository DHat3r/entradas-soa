/** Lógica de las pantallas internas que no depende de React. */
import { ErrorApi, type Puerta, type ResultadoValidacion, type Sector } from "../lib/api";
import { fechaLarga } from "../lib/formato";

/** Suma lo vendido y los ingresos potenciales (incluye cupos apartados aún no pagados). */
export function totalesDe(sectores: Sector[]) {
  return sectores.reduce(
    (acumulado, sector) => ({
      vendidas: acumulado.vendidas + sector.vendidos,
      ingresos: acumulado.ingresos + sector.precio_clp * sector.vendidos,
    }),
    { vendidas: 0, ingresos: 0 },
  );
}

/** Para el ancho de las barras: entre 0 y 100, y 0 si no hay total. */
export function porcentaje(parte: number, total: number): number {
  if (total <= 0) return 0;
  return Math.min(100, Math.max(0, (parte / total) * 100));
}

/** La puerta que se controla: la elegida o, si solo hay una, esa. */
export function puertaElegida(puertas: Puerta[], elegida: string | null): Puerta | null {
  if (puertas.length === 1) return puertas[0];
  return puertas.find((puerta) => puerta.evento_id === elegida) ?? null;
}

/** Lo que muestra el boleto después de validar: el color nunca va solo, hay texto y símbolo. */
export interface Panel {
  tono: "ok" | "error";
  simbolo: "✓" | "✕";
  titulo: string;
  detalles: string[];
}

export function panelDeResultado(resultado: ResultadoValidacion): Panel {
  const entrada = resultado.entrada;

  if (resultado.resultado === "valida") {
    return {
      tono: "ok",
      simbolo: "✓",
      titulo: "Puede entrar",
      detalles: entrada
        ? [
            `Evento: ${entrada.evento_nombre}`,
            `Sector: ${entrada.sector_nombre}`,
            `Entrada número ${entrada.numero}`,
          ]
        : [],
    };
  }

  if (resultado.resultado === "ya_usada") {
    return {
      tono: "error",
      simbolo: "✕",
      titulo: "Entrada ya usada",
      detalles: entrada?.usada_en ? [`Usada el ${fechaLarga(entrada.usada_en)}`] : [],
    };
  }

  return { tono: "error", simbolo: "✕", titulo: "Código inválido", detalles: [] };
}

/** Con `conEvento`, un 404 también puede ser una entrada de otro evento. */
export function panelDeError(e: unknown, conEvento = false): Panel {
  if (e instanceof ErrorApi && e.estado === 404) {
    return {
      tono: "error",
      simbolo: "✕",
      titulo: "Entrada no encontrada",
      detalles: conEvento ? ["No existe o es de otro evento."] : [],
    };
  }
  const mensaje = e instanceof ErrorApi ? e.message : "Algo salió mal. Intenta de nuevo.";
  return { tono: "error", simbolo: "✕", titulo: mensaje, detalles: [] };
}
