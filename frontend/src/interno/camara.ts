/** Reglas de la lectura por cámara que no dependen de React ni del navegador. */
import { ErrorApi } from "../lib/api";

/** Cuánto tiene que dejar de verse un código para volver a enviarlo. */
export const AUSENCIA_MS = 2000;

/**
 * Decide qué lecturas se envían a validar. La cámara lee el mismo QR varias veces por segundo, y
 * enviarlo de nuevo diría "Entrada ya usada" a quien acaba de entrar. Los tiempos son en ms.
 */
export class FiltroDeLecturas {
  /** Por cada código enviado: la última vez que se vio, o cuándo se puede reintentar. */
  private readonly vistos = new Map<string, { visto: number } | { reintentoEn: number }>();
  private validando = false;

  /** Registra que el código está frente a la cámara. Devuelve true si hay que validarlo. */
  admite(codigo: string, ahora: number): boolean {
    const anterior = this.vistos.get(codigo);
    if (anterior && "visto" in anterior && ahora - anterior.visto < AUSENCIA_MS) {
      anterior.visto = ahora;
      return false;
    }
    if (anterior && "reintentoEn" in anterior && ahora < anterior.reintentoEn) return false;
    if (this.validando) return false;
    this.vistos.set(codigo, { visto: ahora });
    this.validando = true;
    return true;
  }

  /** Cierra la validación en curso. Con `reintentar`, el código vuelve a pasar tras una pausa. */
  terminar(codigo: string, ahora: number, reintentar: boolean): void {
    this.validando = false;
    // La pausa evita repetir la petición en cada lectura mientras el servidor no responde.
    if (reintentar) this.vistos.set(codigo, { reintentoEn: ahora + AUSENCIA_MS });
  }
}

/** Falló la red o el servidor: la entrada no llegó a evaluarse. Un 404 sí es una respuesta. */
export function sePuedeReintentar(e: unknown): boolean {
  return !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;
}

/** Texto para los errores de getUserMedia, que se distinguen por su nombre. */
export function mensajeDeCamara(e: unknown): string {
  switch (e instanceof Error || e instanceof DOMException ? e.name : "") {
    case "NotAllowedError":
    case "SecurityError":
      return "Permite el uso de la cámara en el navegador";
    case "NotFoundError":
    case "OverconstrainedError":
      return "Este equipo no tiene una cámara disponible";
    case "NotReadableError":
    case "AbortError":
      return "La cámara está ocupada. Cierra las otras apps que la usen";
    default:
      return "No se pudo encender la cámara";
  }
}
