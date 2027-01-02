import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ErrorApi, type Evento } from "../lib/api";
import { fechaLarga, pesos } from "../lib/formato";
import { useCarga } from "../lib/useCarga";
import { porcentaje, totalesDe } from "./boletos";
import { Validadores } from "./Validadores";

/** Decorativa: el mismo dato va en texto al lado. */
export function Barra({ parte, total }: { parte: number; total: number }) {
  return (
    <span className="in-barra-ocupacion" aria-hidden="true">
      <span style={{ width: `${porcentaje(parte, total)}%` }} />
    </span>
  );
}

export function EventosInternoPage() {
  const { datos: eventos, error, cargando, recargar } = useCarga(() => api.misEventos());
  const [publicando, setPublicando] = useState<string | null>(null);
  const [errorPublicar, setErrorPublicar] = useState<string | null>(null);

  async function publicar(evento: Evento) {
    // Publicar deja el evento visible al público y no hay forma de despublicarlo desde aquí.
    const confirmado = window.confirm(
      `¿Publicar "${evento.nombre}"? Quedará visible para el público y no se puede volver a ocultar.`,
    );
    if (!confirmado) return;

    setPublicando(evento.id);
    setErrorPublicar(null);
    try {
      await api.publicarEvento(evento.id);
      await recargar();
    } catch (e) {
      setErrorPublicar(
        e instanceof ErrorApi ? e.message : "No pudimos publicar el evento. Intenta de nuevo.",
      );
    } finally {
      setPublicando(null);
    }
  }

  return (
    <section>
      <header className="in-encabezado">
        <h1>Eventos</h1>
        <Link className="boton boton-acento" to="/interno/eventos/nuevo">
          Nuevo evento
        </Link>
      </header>

      {cargando && <p className="cargando">Cargando eventos…</p>}
      {error && (
        <p className="aviso aviso-error" role="alert">
          {error}
        </p>
      )}
      {errorPublicar && (
        <p className="aviso aviso-error" role="alert">
          {errorPublicar}
        </p>
      )}
      {eventos && eventos.length === 0 && (
        <p className="vacio">Aún no tienes eventos. Crea el primero con “Nuevo evento”.</p>
      )}

      {eventos && eventos.length > 0 && (
        <div className="in-lista">
          {eventos.map((evento) => {
            const publicado = evento.estado === "PUBLICADO";
            const totales = totalesDe(evento.sectores);
            return (
              <article key={evento.id} className="in-boleto">
                <div className="in-boleto-cuerpo">
                  <header>
                    <span
                      className={`etiqueta ${publicado ? "in-etiqueta-publicado" : "in-etiqueta-borrador"}`}
                    >
                      {publicado ? "Publicado" : "Borrador"}
                    </span>
                    <h2>{evento.nombre}</h2>
                    <p className="in-ayuda">
                      {fechaLarga(evento.fecha)} · {evento.lugar}
                    </p>
                  </header>

                  <ul className="in-ocupacion">
                    {evento.sectores.map((sector) => (
                      <li key={sector.id}>
                        <strong>{sector.nombre}</strong>
                        <span className="in-precio">{pesos(sector.precio_clp)}</span>
                        <Barra parte={sector.vendidos} total={sector.capacidad} />
                        <span className="in-ayuda">
                          {sector.vendidos} de {sector.capacidad} apartadas o vendidas ·{" "}
                          {sector.disponibles} disponibles
                        </span>
                      </li>
                    ))}
                  </ul>

                  <Validadores eventoId={evento.id} evento={evento.nombre} />
                </div>

                <div className="in-boleto-talon">
                  <p>
                    <strong className="in-cifra">{totales.vendidas}</strong>
                    <span className="in-ayuda">apartadas o vendidas</span>
                  </p>
                  <p>
                    <strong className="in-ingresos">{pesos(totales.ingresos)}</strong>
                    <span className="in-ayuda">ingresos potenciales</span>
                  </p>
                  {publicado ? (
                    <Link className="boton boton-borde" to={`/eventos/${evento.id}`}>
                      Ver como cliente
                    </Link>
                  ) : (
                    <button
                      type="button"
                      className="boton boton-acento"
                      onClick={() => publicar(evento)}
                      disabled={publicando === evento.id}
                    >
                      {publicando === evento.id ? "Publicando…" : "Publicar"}
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
