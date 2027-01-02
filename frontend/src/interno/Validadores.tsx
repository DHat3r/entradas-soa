import { useState, type FormEvent } from "react";
import { api, ErrorApi, type Validador } from "../lib/api";
import { useCarga } from "../lib/useCarga";

function mensajeDe(e: unknown): string {
  return e instanceof ErrorApi ? e.message : "Algo salió mal. Intenta de nuevo.";
}

/** Se carga recién al abrirlo: así la lista de eventos no pide los validadores de todos. */
export function Validadores({ eventoId, evento }: { eventoId: string; evento: string }) {
  const [abierto, setAbierto] = useState(false);

  return (
    <details className="in-validadores" onToggle={(e) => setAbierto(e.currentTarget.open)}>
      <summary>Validadores en la puerta</summary>
      {abierto && <Credenciales eventoId={eventoId} evento={evento} />}
    </details>
  );
}

function Credenciales({ eventoId, evento }: { eventoId: string; evento: string }) {
  const {
    datos: validadores,
    error,
    cargando,
    recargar,
  } = useCarga(() => api.validadores(eventoId), [eventoId]);
  const [correo, setCorreo] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [errorCambio, setErrorCambio] = useState<string | null>(null);

  async function cambiar(cambio: () => Promise<unknown>) {
    setOcupado(true);
    setErrorCambio(null);
    try {
      await cambio();
      await recargar();
    } catch (e) {
      setErrorCambio(mensajeDe(e));
    } finally {
      setOcupado(false);
    }
  }

  function asignar(formulario: FormEvent) {
    formulario.preventDefault();
    void cambiar(async () => {
      await api.asignarValidador(eventoId, correo.trim());
      setCorreo("");
    });
  }

  function quitar(validador: Validador) {
    if (!window.confirm(`¿Quitar a ${validador.nombre} de la puerta de "${evento}"?`)) return;
    void cambiar(() => api.quitarValidador(eventoId, validador.id));
  }

  return (
    <div className="in-validadores-cuerpo">
      {cargando && <p className="in-ayuda">Cargando validadores…</p>}
      {(error || errorCambio) && (
        <p className="aviso aviso-error" role="alert">
          {errorCambio ?? error}
        </p>
      )}
      {validadores && validadores.length === 0 && (
        <p className="in-ayuda">
          Nadie controla la puerta todavía. Asigna un validador para que pueda escanear.
        </p>
      )}
      {validadores && validadores.length > 0 && (
        <ul className="in-credenciales">
          {validadores.map((validador) => (
            <li key={validador.id} className="in-credencial">
              <div>
                <strong>{validador.nombre}</strong>
                <span>{validador.correo}</span>
              </div>
              <button
                type="button"
                className="boton boton-borde"
                onClick={() => quitar(validador)}
                disabled={ocupado}
                aria-label={`Quitar a ${validador.nombre}`}
              >
                Quitar
              </button>
            </li>
          ))}
        </ul>
      )}

      <form className="in-asignar" onSubmit={asignar}>
        <label className="campo">
          Correo del validador
          <input
            type="email"
            autoComplete="off"
            required
            value={correo}
            onChange={(e) => setCorreo(e.target.value)}
          />
        </label>
        <button type="submit" className="boton" disabled={ocupado}>
          Asignar
        </button>
      </form>
    </div>
  );
}
