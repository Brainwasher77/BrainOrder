-- Un buzón por computador vinculado. La nube nunca ve la llave: solo nombres, tamaños y texto cifrado.
CREATE TABLE buzones (id TEXT PRIMARY KEY, token TEXT NOT NULL, creado INTEGER NOT NULL, visto INTEGER NOT NULL);
-- paquetes grandes del computador al celular (catálogo, carátulas), en trozos
CREATE TABLE paquetes (buzon TEXT NOT NULL, nombre TEXT NOT NULL, version TEXT NOT NULL, trozos INTEGER NOT NULL,
  PRIMARY KEY (buzon, nombre));
CREATE TABLE trozos (buzon TEXT NOT NULL, nombre TEXT NOT NULL, version TEXT NOT NULL, i INTEGER NOT NULL,
  datos TEXT NOT NULL, PRIMARY KEY (buzon, nombre, version, i));
-- cambios del celular al computador
CREATE TABLE cambios (buzon TEXT NOT NULL, id TEXT NOT NULL, seq INTEGER NOT NULL, tomado INTEGER NOT NULL DEFAULT 0,
  datos TEXT NOT NULL, PRIMARY KEY (buzon, id));
