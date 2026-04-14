-- Crear la base de datos
CREATE DATABASE AnalisisOpinionesClientes;
GO

USE AnalisisOpinionesClientes;
GO

-- Creaci�n de tablas de dimensiones

-- Dimensi�n Producto
CREATE TABLE D_Producto (
    producto_id INT IDENTITY(1,1) PRIMARY KEY,
    producto_origen_id VARCHAR(50),
    nombre_producto NVARCHAR(200) NOT NULL,
    categoria NVARCHAR(100),
    subcategoria NVARCHAR(100),
    marca NVARCHAR(100),
    precio DECIMAL(10, 2),
    fecha_carga DATETIME DEFAULT GETDATE(),
    activo BIT DEFAULT 1
);

-- Dimensi�n Fecha
CREATE TABLE D_Fecha (
    fecha_id INT PRIMARY KEY,
    fecha_completa DATE NOT NULL,
    anio INT NOT NULL,
    mes INT NOT NULL,
    nombre_mes NVARCHAR(20) NOT NULL,
    trimestre INT NOT NULL,
    semana_anio INT NOT NULL,
    dia_semana INT NOT NULL,
    nombre_dia NVARCHAR(20) NOT NULL,
    es_fin_semana BIT DEFAULT 0,
    es_feriado BIT DEFAULT 0
);

-- Dimensi�n Canal
CREATE TABLE D_Canal (
    canal_id INT IDENTITY(1,1) PRIMARY KEY,
    nombre_canal NVARCHAR(50) NOT NULL,
    tipo_canal NVARCHAR(30) NOT NULL,
    descripcion NVARCHAR(200),
    fecha_carga DATETIME DEFAULT GETDATE()
);

-- Dimensi�n Cliente (anonimizada)
CREATE TABLE D_Cliente (
    cliente_id INT IDENTITY(1,1) PRIMARY KEY,
    cliente_origen_id VARCHAR(50),
    rango_edad NVARCHAR(20),
    genero CHAR(1),
    ubicacion NVARCHAR(100),
    tipo_cliente NVARCHAR(50),
    fecha_carga DATETIME DEFAULT GETDATE()
);

-- Dimensi�n Sentimiento
CREATE TABLE D_Sentimiento (
    sentimiento_id INT IDENTITY(1,1) PRIMARY KEY,
    clasificacion NVARCHAR(20) NOT NULL,
    nivel_confianza DECIMAL(3, 2),
    puntuacion INT,
    descripcion NVARCHAR(100),
    CHECK (clasificacion IN ('Positivo', 'Negativo', 'Neutro'))
);

-- Tabla de Hechos
CREATE TABLE H_Opiniones (
    opinion_id BIGINT IDENTITY(1,1) PRIMARY KEY,
    producto_id INT NOT NULL,
    fecha_id INT NOT NULL,
    canal_id INT NOT NULL,
    cliente_id INT,
    sentimiento_id INT NOT NULL,
    calificacion_numerica DECIMAL(2, 1),
    texto_opinion NVARCHAR(MAX),
    idioma NVARCHAR(10),
    palabras_clave NVARCHAR(500),
    fecha_proceso DATETIME DEFAULT GETDATE(),
    
    -- Restricciones de clave for�nea
    CONSTRAINT FK_Opiniones_Producto FOREIGN KEY (producto_id) REFERENCES D_Producto(producto_id),
    CONSTRAINT FK_Opiniones_Fecha FOREIGN KEY (fecha_id) REFERENCES D_Fecha(fecha_id),
    CONSTRAINT FK_Opiniones_Canal FOREIGN KEY (canal_id) REFERENCES D_Canal(canal_id),
    CONSTRAINT FK_Opiniones_Cliente FOREIGN KEY (cliente_id) REFERENCES D_Cliente(cliente_id),
    CONSTRAINT FK_Opiniones_Sentimiento FOREIGN KEY (sentimiento_id) REFERENCES D_Sentimiento(sentimiento_id)
);

-- Crear �ndices para mejorar el rendimiento
CREATE INDEX IX_Opiniones_Producto ON H_Opiniones(producto_id);
CREATE INDEX IX_Opiniones_Fecha ON H_Opiniones(fecha_id);
CREATE INDEX IX_Opiniones_Canal ON H_Opiniones(canal_id);
CREATE INDEX IX_Opiniones_Sentimiento ON H_Opiniones(sentimiento_id);
CREATE INDEX IX_Opiniones_Fecha_Producto ON H_Opiniones(fecha_id, producto_id);

-- Insertar datos iniciales en dimensiones b�sicas

-- Canales predefinidos
INSERT INTO D_Canal (nombre_canal, tipo_canal, descripcion) VALUES
('Encuesta Interna', 'CSV', 'Encuestas de satisfacci�n realizadas internamente'),
('Rese�as Web', 'Base de Datos', 'Rese�as publicadas en el sitio web'),
('Twitter', 'API', 'Comentarios extra�dos de Twitter/X'),
('Facebook', 'API', 'Comentarios extra�dos de Facebook'),
('Instagram', 'API', 'Comentarios extra�dos de Instagram');

-- Sentimientos predefinidos
INSERT INTO D_Sentimiento (clasificacion, nivel_confianza, puntuacion, descripcion) VALUES
('Positivo', 0.95, 5, 'Opini�n muy positiva'),
('Positivo', 0.85, 4, 'Opini�n positiva'),
('Neutro', 0.75, 3, 'Opini�n neutral'),
('Negativo', 0.85, 2, 'Opini�n negativa'),
('Negativo', 0.95, 1, 'Opini�n muy negativa');

-- Procedimiento almacenado para poblar la dimensi�n fecha
CREATE PROCEDURE sp_PoblarDimensionFecha
    @fecha_inicio DATE,
    @fecha_fin DATE
AS
BEGIN
    SET NOCOUNT ON;
    
    DECLARE @fecha_actual DATE = @fecha_inicio;
    
    WHILE @fecha_actual <= @fecha_fin
    BEGIN
        INSERT INTO D_Fecha (
            fecha_id,
            fecha_completa,
            anio,
            mes,
            nombre_mes,
            trimestre,
            semana_anio,
            dia_semana,
            nombre_dia,
            es_fin_semana
        )
        VALUES (
            CONVERT(INT, FORMAT(@fecha_actual, 'yyyyMMdd')),
            @fecha_actual,
            YEAR(@fecha_actual),
            MONTH(@fecha_actual),
            DATENAME(month, @fecha_actual),
            DATEPART(quarter, @fecha_actual),
            DATEPART(week, @fecha_actual),
            DATEPART(weekday, @fecha_actual),
            DATENAME(weekday, @fecha_actual),
            CASE WHEN DATEPART(weekday, @fecha_actual) IN (1, 7) THEN 1 ELSE 0 END
        );
        
        SET @fecha_actual = DATEADD(day, 1, @fecha_actual);
    END
END;
GO

-- Vista para an�lisis de satisfacci�n por producto
CREATE VIEW V_SatisfaccionProducto AS
SELECT 
    p.nombre_producto,
    p.categoria,
    d.anio,
    d.mes,
    COUNT(*) as total_opiniones,
    SUM(CASE WHEN s.clasificacion = 'Positivo' THEN 1 ELSE 0 END) as opiniones_positivas,
    SUM(CASE WHEN s.clasificacion = 'Neutro' THEN 1 ELSE 0 END) as opiniones_neutras,
    SUM(CASE WHEN s.clasificacion = 'Negativo' THEN 1 ELSE 0 END) as opiniones_negativas,
    AVG(h.calificacion_numerica) as calificacion_promedio,
    (SUM(CASE WHEN s.clasificacion = 'Positivo' THEN 1 ELSE 0 END) * 100.0 / COUNT(*)) as porcentaje_satisfaccion
FROM H_Opiniones h
JOIN D_Producto p ON h.producto_id = p.producto_id
JOIN D_Fecha d ON h.fecha_id = d.fecha_id
JOIN D_Sentimiento s ON h.sentimiento_id = s.sentimiento_id
GROUP BY p.nombre_producto, p.categoria, d.anio, d.mes;
GO