import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, ErrorApi } from "../lib/api";
import { recordarDestino, tomarDestino } from "../lib/destino";
import { rutaSegura, useSesion } from "../lib/sesion";
import { leerToken } from "../lib/token";

function useEnvio() {
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  async function enviar(accion: () => Promise<void>) {
    setEnviando(true);
    setError(null);
    try {
      await accion();
    } catch (e) {
      setError(e instanceof ErrorApi ? e.message : "Algo salió mal. Intenta de nuevo.");
      setEnviando(false);
    }
  }

  return { error, enviando, enviar };
}

/** Título que toma el foco al aparecer, para que un lector de pantalla anuncie el cambio. */
function TituloConFoco({ children }: { children: string }) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => titulo.current?.focus(), []);

  return (
    <h1 ref={titulo} tabIndex={-1}>
      {children}
    </h1>
  );
}

export function IngresarPage() {
  const [parametros] = useSearchParams();
  const destino = rutaSegura(parametros.get("volver"), "/");
  const { usuario, refrescar } = useSesion();
  const navegar = useNavigate();
  const { error, enviando, enviar } = useEnvio();
  const [correo, setCorreo] = useState("");
  const [password, setPassword] = useState("");

  if (usuario) return <Navigate to={destino} replace />;

  function alEnviar(formulario: FormEvent) {
    formulario.preventDefault();
    void enviar(async () => {
      await api.ingresar(correo, password);
      await refrescar();
      navegar(destino, { replace: true });
    });
  }

  return (
    <section className="acceso">
      <h1>Ingresar</h1>
      <form className="formulario" onSubmit={alEnviar}>
        <label className="campo">
          Correo
          <input
            type="email"
            autoComplete="email"
            required
            value={correo}
            onChange={(e) => setCorreo(e.target.value)}
          />
        </label>
        <label className="campo">
          Contraseña
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <p className="aviso aviso-error" role="alert">
            {error}
          </p>
        )}
        <button className="boton boton-acento boton-ancho" disabled={enviando}>
          {enviando ? "Ingresando…" : "Ingresar"}
        </button>
      </form>
      <p className="acceso-cambio">
        ¿No tienes cuenta?{" "}
        <Link to={`/registro?volver=${encodeURIComponent(destino)}`}>Crea una</Link>
      </p>
    </section>
  );
}

export function RegistroPage() {
  const [parametros] = useSearchParams();
  const destino = rutaSegura(parametros.get("volver"), "/");
  const { usuario } = useSesion();
  const { error, enviando, enviar } = useEnvio();
  const [enviadoA, setEnviadoA] = useState<string | null>(null);
  const [nombre, setNombre] = useState("");
  const [correo, setCorreo] = useState("");
  const [password, setPassword] = useState("");

  if (usuario) return <Navigate to={destino} replace />;

  function alEnviar(formulario: FormEvent) {
    formulario.preventDefault();
    void enviar(async () => {
      await api.registrar(nombre, correo, password);
      recordarDestino(destino);
      setEnviadoA(correo);
    });
  }

  // El mismo texto para un correo nuevo y uno con cuenta: la web no debe revelar cuál es.
  if (enviadoA) {
    return (
      <section className="acceso">
        <TituloConFoco>Revisa tu correo</TituloConFoco>
        <div className="acceso-mensaje">
          <p>
            Enviamos un mensaje a <strong>{enviadoA}</strong>.
          </p>
          <p>Abre el enlace para activar tu cuenta. Vence en 24 horas.</p>
          <p>Si no lo ves, revisa la carpeta de spam.</p>
        </div>
      </section>
    );
  }

  return (
    <section className="acceso">
      <h1>Crear cuenta</h1>
      <form className="formulario" onSubmit={alEnviar}>
        <label className="campo">
          Nombre
          <input
            autoComplete="name"
            required
            minLength={2}
            maxLength={120}
            value={nombre}
            onChange={(e) => setNombre(e.target.value)}
          />
        </label>
        <label className="campo">
          Correo
          <input
            type="email"
            autoComplete="email"
            required
            value={correo}
            onChange={(e) => setCorreo(e.target.value)}
          />
          <small>Aquí te enviaremos tus entradas.</small>
        </label>
        <label className="campo">
          Contraseña
          <input
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            maxLength={128}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <small>Al menos 8 caracteres.</small>
        </label>
        {error && (
          <p className="aviso aviso-error" role="alert">
            {error}
          </p>
        )}
        <button className="boton boton-acento boton-ancho" disabled={enviando}>
          {enviando ? "Creando…" : "Crear cuenta"}
        </button>
      </form>
      <p className="acceso-cambio">
        ¿Ya tienes cuenta? <Link to={`/ingresar?volver=${encodeURIComponent(destino)}`}>Ingresa</Link>
      </p>
    </section>
  );
}

export function ConfirmarPage() {
  const token = leerToken(useLocation().hash);
  const { error, enviando, enviar } = useEnvio();
  /** Queda definido cuando la cuenta ya está confirmada. */
  const [destino, setDestino] = useState<string | null>(null);

  // Se confirma al pulsar y no al cargar: los antivirus de correo abren los enlaces solos.
  function confirmar(token: string) {
    void enviar(async () => {
      await api.confirmar(token);
      setDestino(tomarDestino());
    });
  }

  if (destino) {
    return (
      <section className="acceso">
        <TituloConFoco>Tu cuenta está lista</TituloConFoco>
        <div className="acceso-mensaje">
          <p>Ya puedes ingresar con tu correo y tu contraseña.</p>
          <Link
            className="boton boton-acento boton-ancho"
            to={`/ingresar?volver=${encodeURIComponent(destino)}`}
          >
            Ingresar
          </Link>
        </div>
      </section>
    );
  }

  return (
    <section className="acceso">
      <h1>Activar cuenta</h1>
      <div className="acceso-mensaje">
        {token ? (
          <>
            <p>Pulsa el botón para terminar de crear tu cuenta.</p>
            {error && (
              <p className="aviso aviso-error" role="alert">
                {error}
              </p>
            )}
            <button
              className="boton boton-acento boton-ancho"
              disabled={enviando}
              onClick={() => confirmar(token)}
            >
              {enviando ? "Confirmando…" : "Confirmar mi cuenta"}
            </button>
          </>
        ) : (
          <p className="aviso aviso-error">
            El enlace está incompleto. Ábrelo de nuevo desde el correo.
          </p>
        )}
        {(error || !token) && (
          <p className="acceso-cambio">
            <Link to="/registro">Volver a registrarme</Link>
          </p>
        )}
      </div>
    </section>
  );
}
