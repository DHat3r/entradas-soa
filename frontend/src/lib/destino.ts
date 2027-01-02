import { rutaSegura } from "./sesion";

const CLAVE = "destino-tras-registro";

/**
 * Recuerda a dónde iba quien se registra a mitad de una compra. Va en localStorage porque el
 * enlace del correo se abre en otra pestaña, que no comparte sessionStorage.
 */
export function recordarDestino(ruta: string): void {
  try {
    localStorage.setItem(CLAVE, ruta);
  } catch {
    // Sin almacenamiento, al confirmar se vuelve a la portada.
  }
}

/** Devuelve el destino guardado y lo borra, para que no afecte a otro registro. */
export function tomarDestino(): string {
  try {
    const ruta = localStorage.getItem(CLAVE);
    localStorage.removeItem(CLAVE);
    return rutaSegura(ruta, "/");
  } catch {
    return "/";
  }
}
