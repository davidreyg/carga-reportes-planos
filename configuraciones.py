from dataclasses import dataclass


@dataclass(frozen=True)
class DatasetConfig:
    name: str
    columns: tuple[str, ...]
    int_columns: tuple[str, ...]
    float_columns: tuple[str, ...]
    date_columns: tuple[str, ...]
    default_table: str
    table_env_var: str
    default_excel_path: str
    excel_env_var: str
    legacy_excel_env_var: str | None = None


EMERGENCIAS = DatasetConfig(
    name="emergencias",
    columns=(
        "cod_eess", "eess", "e_ubigeo", "e_dpto", "e_prov", "e_dist", "e_cod_disa",
        "e_disa", "e_cod_red", "e_red", "e_cod_mred", "e_mred", "tip_eess",
        "cat_eess", "nro_hc", "nombre", "apellido", "direccion", "tip_doc",
        "documento", "cod_etnia", "etnia", "cod_financia", "financia", "cod_sexo",
        "sexo", "edad", "cod_t_edad", "t_edad", "pac_resha", "pac_rhdpto",
        "pac_rhprov", "pac_rhdist", "pac_proce", "pac_dpto", "pac_prov",
        "pac_dist", "acomp", "acomp_doc", "cod_mot_aten", "mot_aten", "ocurren",
        "ocu_dpto", "ocu_prov", "ocu_dist", "cod_ups", "ups", "f_aten", "h_aten",
        "f_egreso", "h_egreso", "estancia", "cod_cond_egre", "condicion_egre",
        "observ", "obs_fing", "obs_hing", "obs_fegr", "obs_hegr", "obs_cama",
        "obs_prof", "obs_prof_nombre", "destino", "des_estab", "des_serv",
        "cod_prio", "prioridad", "cod_f_ing", "form_ing", "cod_medico", "medico",
        "colegio_gprof", "coddiag1", "tipdiag1", "coddiag2", "tipdiag2",
        "coddiag3", "tipdiag3", "coddiag4", "tipdiag4", "codcpt1", "codcpt2",
        "codcpt3", "codcpt4", "obs_diag1", "obs_diag2", "diag1_des", "diag2_des",
        "diag3_des", "diag4_des", "cpt1_des", "cpt2_des", "cpt3_des", "cpt4_des",
        "obs_diag1_des", "obs_diag2_des", "anio", "mes",
    ),
    int_columns=(
        "cod_eess", "nro_hc", "documento", "cod_financia", "cod_sexo", "edad",
        "cod_t_edad", "pac_resha", "pac_proce", "acomp_doc", "cod_mot_aten",
        "ocurren", "cod_ups", "estancia", "cod_cond_egre", "destino", "cod_prio",
        "cod_f_ing", "anio", "mes",
    ),
    float_columns=("cod_medico",),
    date_columns=("f_aten", "f_egreso"),
    default_table="dbo.emergencias",
    table_env_var="DB_TABLE_EMERGENCIAS",
    default_excel_path="input/Emergencia 2026 - HH.xlsx",
    excel_env_var="EXCEL_PATH_EMERGENCIAS",
    legacy_excel_env_var="EXCEL_PATH",
)


HOSPITALIZACIONES = DatasetConfig(
    name="hospitalizaciones",
    columns=(
        "cod_eess", "eess", "e_ubigeo", "e_dpto", "e_prov", "e_dist", "e_cod_disa",
        "e_disa", "e_cod_red", "e_red", "e_cod_mred", "e_mred", "tip_eess",
        "cat_eess", "nro_hc", "nombre", "apellido", "tip_doc", "documento",
        "cod_etnia", "etnia", "cod_sexo", "sexo", "edad", "cod_t_edad", "t_edad",
        "pac_ubigeo", "pac_dpto", "pac_prov", "pac_dist", "f_ingreso", "f_egreso",
        "estancia", "cod_ups", "ups", "cod_cond_egre", "condicion_egre",
        "cod_financia", "financia", "cod_estadio", "estadio", "cod_t", "valor_t",
        "cod_n", "valor_n", "cod_m", "valor_m", "cod_tratam", "tratamiento",
        "g_prof_parto", "grp_prof_parto", "f_parto", "rn_vivo", "rn_muerto",
        "cod_medico", "medico", "colegio_gprof", "diag1", "diag2", "diag3",
        "diag4", "causa_ext1", "causa_ext2", "cpt1", "cpt2", "cpt3", "cpt4",
        "diag1_des", "diag2_des", "diag3_des", "diag4_des", "causa_ext1_des",
        "causa_ext2_des", "cpt1_des", "cpt2_des", "cpt3_des", "cpt4_des",
        "anio", "mes",
    ),
    int_columns=(
        "cod_eess", "e_ubigeo", "e_cod_disa", "e_cod_red", "e_cod_mred",
        "nro_hc", "documento", "cod_etnia", "cod_sexo", "edad", "cod_t_edad",
        "pac_ubigeo", "estancia", "cod_ups", "cod_cond_egre", "cod_financia",
        "rn_vivo", "rn_muerto", "anio", "mes",
    ),
    float_columns=("cod_medico",),
    date_columns=("f_ingreso", "f_egreso"),
    default_table="dbo.hospitalizaciones",
    table_env_var="DB_TABLE_HOSPITALIZACIONES",
    default_excel_path="input/EGRESOS 2026 - HH.xlsx",
    excel_env_var="EXCEL_PATH_HOSPITALIZACIONES",
)
