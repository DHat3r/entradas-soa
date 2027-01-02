import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import { ConfirmarPage, RegistroPage } from "./AccesoPages";

vi.mock("../lib/sesion", async (original) => ({
  ...(await original<typeof import("../lib/sesion")>()),
  useSesion: () => ({ usuario: null, cargando: false, refrescar: vi.fn(), salir: vi.fn() }),
}));

async function registrarseDesde(ruta: string) {
  render(
    <MemoryRouter initialEntries={[ruta]}>
      <RegistroPage />
    </MemoryRouter>,
  );
  fireEvent.change(screen.getByLabelText("Nombre"), { target: { value: "Ana" } });
  fireEvent.change(screen.getByLabelText(/^Correo/), { target: { value: "ana@correo.cl" } });
  fireEvent.change(screen.getByLabelText(/^Contraseña/), { target: { value: "Clave1234" } });
  fireEvent.click(screen.getByRole("button", { name: "Crear cuenta" }));
  await screen.findByText("Revisa tu correo");
  cleanup();
}

/** Confirma como si el enlace se abriera en otra pestaña, y devuelve a dónde lleva "Ingresar". */
async function confirmar() {
  render(
    <MemoryRouter initialEntries={["/confirmar#token"]}>
      <ConfirmarPage />
    </MemoryRouter>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Confirmar mi cuenta" }));
  const enlace = await screen.findByRole("link", { name: "Ingresar" });
  cleanup();
  return enlace.getAttribute("href");
}

describe("registro a mitad de una compra", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.spyOn(api, "registrar").mockResolvedValue(undefined as never);
    vi.spyOn(api, "confirmar").mockResolvedValue(undefined as never);
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("después de confirmar vuelve al evento", async () => {
    await registrarseDesde("/registro?volver=%2Feventos%2F7");
    expect(await confirmar()).toBe("/ingresar?volver=%2Feventos%2F7");
  });

  it("el destino se usa una sola vez", async () => {
    await registrarseDesde("/registro?volver=%2Feventos%2F7");
    await confirmar();
    expect(await confirmar()).toBe("/ingresar?volver=%2F");
  });

  it("un registro desde el menú no hereda el destino de otro", async () => {
    await registrarseDesde("/registro?volver=%2Feventos%2F7");
    await registrarseDesde("/registro");
    expect(await confirmar()).toBe("/ingresar?volver=%2F");
  });

  it("no acepta un destino de otro sitio", async () => {
    localStorage.setItem("destino-tras-registro", "//malo.cl");
    expect(await confirmar()).toBe("/ingresar?volver=%2F");
  });
});
