import { describe, expect, it } from "vitest";
import { ErrorApi, type Puerta, type Sector } from "../lib/api";
import { panelDeError, panelDeResultado, porcentaje, puertaElegida, totalesDe } from "./boletos";

function puerta(evento_id: string): Puerta {
  return { evento_id, nombre: "Obra", lugar: "Teatro", fecha: "", emitidas: 0, ingresaron: 0 };
}

describe("totalesDe", () => {
  it("suma lo vendido y los ingresos de todos los sectores", () => {
    const sector = { id: "", nombre: "", capacidad: 10, disponibles: 0 };
    const sectores: Sector[] = [
      { ...sector, precio_clp: 1000, vendidos: 2 },
      { ...sector, precio_clp: 5000, vendidos: 1 },
    ];

    expect(totalesDe(sectores)).toEqual({ vendidas: 3, ingresos: 7000 });
  });
});

describe("porcentaje", () => {
  it("queda entre 0 y 100 y no divide por cero", () => {
    expect(porcentaje(3, 12)).toBe(25);
    expect(porcentaje(0, 0)).toBe(0);
    expect(porcentaje(15, 10)).toBe(100);
  });
});

describe("puertaElegida", () => {
  it("elige sola la única puerta", () => {
    expect(puertaElegida([puerta("a")], null)?.evento_id).toBe("a");
  });

  it("con varias espera la elección", () => {
    const puertas = [puerta("a"), puerta("b")];

    expect(puertaElegida(puertas, null)).toBeNull();
    expect(puertaElegida(puertas, "b")?.evento_id).toBe("b");
    expect(puertaElegida(puertas, "quitada")).toBeNull();
  });

  it("sin puertas no hay nada que elegir", () => {
    expect(puertaElegida([], "a")).toBeNull();
  });
});

describe("panel de la puerta", () => {
  it("acepta una entrada válida con texto y símbolo", () => {
    const panel = panelDeResultado({ resultado: "valida", mensaje: "" });

    expect(panel).toMatchObject({ tono: "ok", simbolo: "✓", titulo: "Puede entrar" });
  });

  it("en una puerta con evento, un 404 avisa que puede ser de otro evento", () => {
    const error = new ErrorApi(404, "no_encontrado", "Entrada no encontrada");

    expect(panelDeError(error, true).detalles).toHaveLength(1);
    expect(panelDeError(error).detalles).toEqual([]);
  });
});
