import { describe, expect, it } from "vitest";
import { ErrorApi } from "../lib/api";
import { FiltroDeLecturas, mensajeDeCamara, sePuedeReintentar } from "./camara";

/** Lee el código cada 200 ms entre dos instantes y cuenta cuántas veces habría que validarlo. */
function sostener(filtro: FiltroDeLecturas, codigo: string, desde: number, hasta: number) {
  let envios = 0;
  for (let t = desde; t <= hasta; t += 200) {
    if (filtro.admite(codigo, t)) {
      envios++;
      filtro.terminar(codigo, t, false);
    }
  }
  return envios;
}

describe("FiltroDeLecturas", () => {
  it("envía una sola vez un código sostenido frente a la cámara", () => {
    expect(sostener(new FiltroDeLecturas(), "a", 0, 10_000)).toBe(1);
  });

  it("envía enseguida otro código, sin olvidar el anterior", () => {
    const filtro = new FiltroDeLecturas();
    sostener(filtro, "a", 0, 400);

    expect(sostener(filtro, "b", 600, 1000)).toBe(1);
    expect(filtro.admite("a", 1200)).toBe(false);
  });

  it("acepta de nuevo un código que dejó de verse 2 segundos", () => {
    const filtro = new FiltroDeLecturas();
    filtro.admite("a", 0);
    filtro.terminar("a", 100, false);

    expect(filtro.admite("a", 2000)).toBe(true);
  });

  it("ignora los parpadeos cortos de lectura, aunque se acumulen", () => {
    const filtro = new FiltroDeLecturas();
    filtro.admite("a", 0);
    filtro.terminar("a", 100, false);

    expect([1900, 3800, 5700].map((t) => filtro.admite("a", t))).toEqual([false, false, false]);
  });

  it("no envía otro código mientras hay una validación en curso", () => {
    const filtro = new FiltroDeLecturas();
    expect(filtro.admite("a", 0)).toBe(true);

    expect(filtro.admite("b", 200)).toBe(false);
    filtro.terminar("a", 400, false);
    expect(filtro.admite("b", 600)).toBe(true);
  });

  it("reintenta tras un fallo de red, con una pausa", () => {
    const filtro = new FiltroDeLecturas();
    filtro.admite("a", 0);
    filtro.terminar("a", 500, true);

    expect(filtro.admite("a", 700)).toBe(false);
    expect(filtro.admite("a", 2400)).toBe(false);
    expect(filtro.admite("a", 2500)).toBe(true);
  });
});

describe("sePuedeReintentar", () => {
  it("solo cuando falló la red o el servidor", () => {
    expect(sePuedeReintentar(new ErrorApi(0, "sin_conexion", ""))).toBe(true);
    expect(sePuedeReintentar(new ErrorApi(503, "no_disponible", ""))).toBe(true);
    expect(sePuedeReintentar(new ErrorApi(404, "no_encontrado", ""))).toBe(false);
  });
});

describe("mensajeDeCamara", () => {
  it("explica el permiso denegado, la cámara ausente y la ocupada", () => {
    const de = (nombre: string) => mensajeDeCamara(new DOMException("", nombre));

    expect(de("NotAllowedError")).toBe("Permite el uso de la cámara en el navegador");
    expect(de("NotFoundError")).toMatch(/no tiene/);
    expect(de("NotReadableError")).toMatch(/ocupada/);
  });
});
