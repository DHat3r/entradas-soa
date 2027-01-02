import { useEffect, useRef, useState } from "react";
import { mensajeDeCamara } from "./camara";

const ENTRE_LECTURAS_MS = 200;
const ANCHO_MAXIMO = 640;

/** Lee códigos QR con la cámara. Se enciende solo al pedirlo y avisa cada lectura. */
export function CamaraQR({ alLeer }: { alLeer: (codigo: string) => void }) {
  const [encendida, setEncendida] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const visor = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  // El ciclo de lectura vive más que un render y necesita la función vigente.
  const avisar = useRef(alLeer);
  useEffect(() => {
    avisar.current = alLeer;
  });

  useEffect(() => {
    if (!encendida) return;
    let cancelado = false;
    let flujo: MediaStream | undefined;
    let espera: number | undefined;

    function fallar(mensaje: string) {
      if (cancelado) return;
      setError(mensaje);
      setEncendida(false);
    }

    async function encender() {
      if (!navigator.mediaDevices) {
        return fallar("La cámara solo funciona con una conexión segura (HTTPS)");
      }
      try {
        flujo = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
          audio: false,
        });
        const pantalla = video.current;
        // Si se apagó mientras el navegador pedía permiso, la cámara se suelta de inmediato.
        if (cancelado || !pantalla) return flujo.getTracks().forEach((pista) => pista.stop());
        flujo.getVideoTracks()[0].onended = () => fallar("La cámara se detuvo");
        pantalla.srcObject = flujo;
        await pantalla.play();
        // Se carga recién aquí para que no pese en la web de clientes.
        const { default: jsQR } = await import("jsqr");
        const lienzo = document.createElement("canvas");
        const contexto = lienzo.getContext("2d", { willReadFrequently: true })!;

        // Cada lectura agenda la siguiente al terminar, así nunca hay dos a la vez.
        const leer = () => {
          if (cancelado) return;
          const { videoWidth, videoHeight } = pantalla;
          if (videoWidth) {
            lienzo.width = Math.min(ANCHO_MAXIMO, videoWidth);
            lienzo.height = Math.round((videoHeight * lienzo.width) / videoWidth);
            contexto.drawImage(pantalla, 0, 0, lienzo.width, lienzo.height);
            const imagen = contexto.getImageData(0, 0, lienzo.width, lienzo.height);
            const qr = jsQR(imagen.data, imagen.width, imagen.height, {
              inversionAttempts: "dontInvert",
            });
            if (qr?.data) avisar.current(qr.data);
          }
          espera = window.setTimeout(leer, ENTRE_LECTURAS_MS);
        };
        leer();
      } catch (e) {
        fallar(mensajeDeCamara(e));
      }
    }

    function alOcultar() {
      if (document.hidden) setEncendida(false);
    }

    document.addEventListener("visibilitychange", alOcultar);
    // En el teléfono deja el video y el resultado juntos en pantalla.
    visor.current?.scrollIntoView?.({ block: "start" });
    void encender();

    return () => {
      cancelado = true;
      window.clearTimeout(espera);
      flujo?.getTracks().forEach((pista) => pista.stop());
      document.removeEventListener("visibilitychange", alOcultar);
    };
  }, [encendida]);

  return (
    <div className="in-camara" ref={visor}>
      <button
        type="button"
        className="boton boton-borde"
        onClick={() => {
          setError(null);
          setEncendida(!encendida);
        }}
      >
        {encendida ? "Apagar la cámara" : "Usar la cámara"}
      </button>
      {error && (
        <p className="aviso aviso-error" role="alert">
          {error}. Puedes escribir el código en el campo.
        </p>
      )}
      {encendida && (
        <div className="in-visor">
          <video ref={video} playsInline muted aria-label="Imagen de la cámara" />
          <span className="in-guia" aria-hidden="true" />
        </div>
      )}
    </div>
  );
}
