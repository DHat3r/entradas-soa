import { useRef, useState, type FormEvent, type RefObject } from "react";
import { api, type Puerta } from "../lib/api";
import { fechaLarga } from "../lib/formato";
import { useSesion } from "../lib/sesion";
import { useCarga } from "../lib/useCarga";
import { panelDeError, panelDeResultado, puertaElegida, type Panel } from "./boletos";
import { FiltroDeLecturas, sePuedeReintentar } from "./camara";
import { CamaraQR } from "./CamaraQR";
import { Barra } from "./EventosInternoPage";

/** El organizador escanea directo; el validador primero elige cuál de sus eventos controla. */
export function PuertaPage() {
  const { usuario } = useSesion();
  const campo = useRef<HTMLInputElement>(null);

  return (
    <section className="in-puerta">
      <h1>Control de entradas</h1>
      {usuario?.rol === "validador" ? (
        <PuertaDeValidador campo={campo} />
      ) : (
        <Escaner campo={campo} autoFocus />
      )}
    </section>
  );
}

function PuertaDeValidador({ campo }: { campo: RefObject<HTMLInputElement | null> }) {
  const { datos: puertas, error, cargando, recargar } = useCarga(() => api.misPuertas());
  const [elegida, setElegida] = useState<string | null>(null);
  const puerta = puertas ? puertaElegida(puertas, elegida) : null;

  return (
    <>
      {cargando && <p className="cargando">Cargando tus eventos…</p>}
      {error && (
        <p className="aviso aviso-error" role="alert">
          {error}
        </p>
      )}
      {puertas && puertas.length === 0 && (
        <p className="vacio">
          Todavía no tienes eventos asignados. Pídele al organizador que te agregue.
        </p>
      )}
      {puertas && puertas.length > 0 && (
        <fieldset className="in-puertas">
          <legend>¿Qué puerta controlas?</legend>
          {puertas.map((opcion) => (
            <Opcion
              key={opcion.evento_id}
              puerta={opcion}
              elegida={opcion.evento_id === puerta?.evento_id}
              alElegir={() => setElegida(opcion.evento_id)}
              // Con el mouse se pasa directo al campo. Con teclado no, para poder recorrer opciones.
              alPulsar={() => requestAnimationFrame(() => campo.current?.focus())}
            />
          ))}
        </fieldset>
      )}
      {puerta && (
        <>
          <div className="in-aforo">
            <p>
              <strong>
                {puerta.ingresaron} de {puerta.emitidas}
              </strong>{" "}
              adentro
            </p>
            <Barra parte={puerta.ingresaron} total={puerta.emitidas} />
          </div>
          <Escaner
            key={puerta.evento_id}
            campo={campo}
            eventoId={puerta.evento_id}
            autoFocus={puertas?.length === 1}
            alAceptar={recargar}
          />
        </>
      )}
    </>
  );
}

function Opcion(props: {
  puerta: Puerta;
  elegida: boolean;
  alElegir: () => void;
  alPulsar: () => void;
}) {
  const { puerta, elegida } = props;
  return (
    <label className="in-opcion">
      <span className="in-opcion-cuerpo">
        <strong>{puerta.nombre}</strong>
        <span>
          {fechaLarga(puerta.fecha)} · {puerta.lugar}
        </span>
      </span>
      <span className="in-opcion-talon">
        <input
          type="radio"
          name="puerta"
          checked={elegida}
          onChange={props.alElegir}
          onClick={(e) => {
            if (e.detail > 0) props.alPulsar();
          }}
        />
        <span aria-hidden="true">{elegida ? "Elegida" : "Elegir"}</span>
      </span>
    </label>
  );
}

function Escaner({
  campo,
  eventoId,
  autoFocus,
  alAceptar,
}: {
  campo: RefObject<HTMLInputElement | null>;
  eventoId?: string;
  autoFocus?: boolean;
  alAceptar?: () => void;
}) {
  const [codigo, setCodigo] = useState("");
  const [panel, setPanel] = useState<Panel | null>(null);

  const [filtro] = useState(() => new FiltroDeLecturas());
  const estado = useRef<HTMLDivElement>(null);

  async function validar(valor: string) {
    try {
      const resultado = await api.validarEntrada(valor, eventoId);
      setPanel(panelDeResultado(resultado));
      const valida = resultado.resultado === "valida";
      if (valida) alAceptar?.();
      return { valida, reintentar: false };
    } catch (e) {
      setPanel(panelDeError(e, Boolean(eventoId)));
      return { valida: false, reintentar: sePuedeReintentar(e) };
    }
  }

  async function enviar(formulario: FormEvent) {
    formulario.preventDefault();
    const valor = codigo.trim();
    if (!valor) return;

    // Se limpia antes de esperar la respuesta, para que el lector pueda seguir con la siguiente entrada.
    setCodigo("");
    await validar(valor);
    campo.current?.focus();
  }

  // Sin devolver el foco al campo: en el teléfono abriría el teclado.
  async function leerConCamara(valor: string) {
    if (!filtro.admite(valor, performance.now())) return;
    const { valida, reintentar } = await validar(valor);
    navigator.vibrate?.(valida ? 100 : [100, 80, 100]);
    filtro.terminar(valor, performance.now(), reintentar);
    // El boleto crece al llegar la respuesta y puede quedar cortado bajo el video.
    requestAnimationFrame(() => estado.current?.scrollIntoView?.({ block: "nearest" }));
  }

  return (
    <>
      <form className="formulario" onSubmit={enviar}>
        <label className="campo in-campo-grande">
          Código de la entrada
          <input
            ref={campo}
            autoFocus={autoFocus}
            autoComplete="off"
            spellCheck={false}
            required
            value={codigo}
            onChange={(e) => setCodigo(e.target.value)}
            aria-describedby="ayuda-codigo"
          />
          <small id="ayuda-codigo">Escanea el QR con un lector o pega el código</small>
        </label>
      </form>

      <CamaraQR alLeer={leerConCamara} />

      <div ref={estado} className="in-estado" role="status" aria-live="polite">
        {panel ? (
          <div className={`in-boleto in-resultado in-resultado-${panel.tono}`}>
            <div className="in-boleto-cuerpo">
              <span className="in-simbolo" aria-hidden="true">
                {panel.simbolo}
              </span>
              <div>
                <h2>{panel.titulo}</h2>
                {panel.detalles.map((linea) => (
                  <p key={linea}>{linea}</p>
                ))}
              </div>
            </div>
            <div className="in-boleto-talon" aria-hidden="true">
              {panel.tono === "ok" ? "Admitida" : "No pasa"}
            </div>
          </div>
        ) : (
          <div className="in-boleto in-resultado">
            <div className="in-boleto-cuerpo">
              <p>Esperando el próximo código.</p>
            </div>
            <div className="in-boleto-talon" aria-hidden="true" />
          </div>
        )}
      </div>
    </>
  );
}
