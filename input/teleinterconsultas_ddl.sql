-- DB_DASHBOARD_DEV.dbo.teleinterconsultas definition
-- Tablas volátiles (TRUNCATE + recarga completa en cada exportación del plano)
-- No se define FOREIGN KEY entre cabecera y detalle para permitir TRUNCATE TABLE directo.

-- Drop tables
-- DROP TABLE IF EXISTS DB_DASHBOARD_DEV.dbo.teleinterconsultas_diagnosticos;
-- DROP TABLE IF EXISTS DB_DASHBOARD_DEV.dbo.teleinterconsultas;

CREATE TABLE DB_DASHBOARD_DEV.dbo.teleinterconsultas (
	id_atencion				INT				NOT NULL,
	fecha_exportacion		DATETIME2		NULL,
	tipo_doc				NVARCHAR (20)	COLLATE Modern_Spanish_CI_AS NULL,
	nro_documento			NVARCHAR (25)	COLLATE Modern_Spanish_CI_AS NULL,
	apellidos_nombres		NVARCHAR (250)	COLLATE Modern_Spanish_CI_AS NULL,
	sexo					NVARCHAR (20)	COLLATE Modern_Spanish_CI_AS NULL,
	edad_texto				NVARCHAR (60)	COLLATE Modern_Spanish_CI_AS NULL,
	edad_anios				SMALLINT		NULL,
	edad_meses				TINYINT			NULL,
	edad_dias				TINYINT			NULL,
	fecha_nacimiento		DATE			NULL,
	residencia_raw			NVARCHAR (250)	COLLATE Modern_Spanish_CI_AS NULL,
	departamento			NVARCHAR (100)	COLLATE Modern_Spanish_CI_AS NULL,
	provincia				NVARCHAR (100)	COLLATE Modern_Spanish_CI_AS NULL,
	distrito				NVARCHAR (100)	COLLATE Modern_Spanish_CI_AS NULL,
	fecha_solicitud			DATETIME2		NULL,
	fecha_atencion			DATETIME2		NULL,
	tiempo_respuesta_horas	DECIMAL (10, 2)	NULL,
	especialidad			NVARCHAR (150)	COLLATE Modern_Spanish_CI_AS NULL,
	tipo_servicio			NVARCHAR (100)	COLLATE Modern_Spanish_CI_AS NULL,
	tipo_atencion			NVARCHAR (100)	COLLATE Modern_Spanish_CI_AS NULL,
	ipress_consultora		NVARCHAR (200)	COLLATE Modern_Spanish_CI_AS NULL,
	cod_renipress_consultante	NVARCHAR (20)	COLLATE Modern_Spanish_CI_AS NULL,
	ipress_consultante		NVARCHAR (200)	COLLATE Modern_Spanish_CI_AS NULL,
	numero_fua				NVARCHAR (50)	COLLATE Modern_Spanish_CI_AS NULL,
	usa_equipo_biomedico	BIT				NULL,
	detalle_equipo			NVARCHAR (250)	COLLATE Modern_Spanish_CI_AS NULL,
	relato_medico			NVARCHAR (MAX)	COLLATE Modern_Spanish_CI_AS NULL,
	diagnosticos_raw		NVARCHAR (MAX)	COLLATE Modern_Spanish_CI_AS NULL,
	anio					INT				NULL,
	mes						INT				NULL,
	CONSTRAINT PK_teleinterconsultas PRIMARY KEY CLUSTERED (id_atencion)
);

CREATE INDEX IX_teleinterconsultas_fecha_atencion
	ON DB_DASHBOARD_DEV.dbo.teleinterconsultas (fecha_atencion)
	INCLUDE (especialidad, nro_documento, sexo);

CREATE INDEX IX_teleinterconsultas_documento
	ON DB_DASHBOARD_DEV.dbo.teleinterconsultas (nro_documento);


-- DB_DASHBOARD_DEV.dbo.teleinterconsultas_diagnosticos definition
CREATE TABLE DB_DASHBOARD_DEV.dbo.teleinterconsultas_diagnosticos (
	id_atencion				INT				NOT NULL,
	orden					TINYINT			NOT NULL,
	cod_cie10				NVARCHAR (15)	COLLATE Modern_Spanish_CI_AS NOT NULL,
	descripcion				NVARCHAR (500)	COLLATE Modern_Spanish_CI_AS NULL,
	tipo_diagnostico		NVARCHAR (30)	COLLATE Modern_Spanish_CI_AS NULL,
	CONSTRAINT PK_teleinterconsultas_diagnosticos PRIMARY KEY CLUSTERED (id_atencion, orden)
);

CREATE INDEX IX_teleinterconsultas_diag_cie10
	ON DB_DASHBOARD_DEV.dbo.teleinterconsultas_diagnosticos (cod_cie10, tipo_diagnostico)
	INCLUDE (id_atencion);


/* ============================================================================
-- [FUTURO - NO IMPLEMENTAR AÚN]
-- Tabla caché persistente de pacientes (NO se trunca en recargas) para futura
-- integración con API de RENIEC y evitar consultas repetidas por DNI.
--
-- CREATE TABLE DB_DASHBOARD_DEV.dbo.teleinterconsultas_pacientes (
-- 	tipo_doc				NVARCHAR (20)	COLLATE Modern_Spanish_CI_AS NOT NULL,
-- 	nro_documento			NVARCHAR (25)	COLLATE Modern_Spanish_CI_AS NOT NULL,
-- 	apellido_paterno		NVARCHAR (100)	COLLATE Modern_Spanish_CI_AS NULL,
-- 	apellido_materno		NVARCHAR (100)	COLLATE Modern_Spanish_CI_AS NULL,
-- 	nombres					NVARCHAR (150)	COLLATE Modern_Spanish_CI_AS NULL,
-- 	sexo					NVARCHAR (20)	COLLATE Modern_Spanish_CI_AS NULL,
-- 	fecha_nacimiento		DATE			NULL,
-- 	fuente_datos			NVARCHAR (20)	COLLATE Modern_Spanish_CI_AS NULL,
-- 	fecha_consulta_api		DATETIME2		NULL,
-- 	CONSTRAINT PK_teleinterconsultas_pacientes PRIMARY KEY CLUSTERED (tipo_doc, nro_documento)
-- );
============================================================================ */
