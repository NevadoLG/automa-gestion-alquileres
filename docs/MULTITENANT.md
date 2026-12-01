# AlquiGest AI · arquitectura multitenant local

Una entrada HTTP (`127.0.0.1:8000`) presenta la landing y autentica el espacio de trabajo. El gateway asigna la organización a partir de una sesión de servidor, no de un identificador suministrado por el chat. Los endpoints de operación solo son accesibles a través del gateway y de una sesión válida. La página incluye un identificador de sesión de interfaz para rechazar solicitudes de pestañas antiguas después de cambiar de organización.

| Espacio | Datos | Agentes y estado |
| --- | --- | --- |
| Organización principal | Supabase configurado previamente; solo operaciones autorizadas | Contenedor `alquigest-ai`, memoria y revisiones propias |
| Organización de práctica | Dataset ficticio local de solo lectura (adaptador HTTP en memoria) | Contenedor `alquigest-ai-tenant-b`, memoria y revisiones propias |

Cada runtime tiene red Docker propia y archivo de configuración independiente. Los contenedores de aplicación no publican puertos al host. La clave de Gemini se comparte como recurso académico del operador; no se entrega al navegador. LangSmith queda configurado en el espacio principal, y desactivado por defecto en el espacio de práctica. Los workflows E2/E3 de práctica de n8n siguen siendo compartidos y sin datos de clientes ni escrituras.

## Ejecución

1. Ejecutar `activar_multitenant.py` desde la raíz del proyecto con el entorno virtual. Elegir una contraseña distinta por organización (mínimo 12 caracteres).
2. `docker compose up --build -d`.
3. Entrar a `http://localhost:8000`, abrir la plataforma y elegir una organización. Cambiar de organización desde el menú lateral.
4. Para evidenciar el aislamiento, consultar `DEP-101` en ambos espacios. En práctica, el dataset local contiene alquiler S/820 y agua S/39.50. En el principal, la respuesta depende de Supabase.

No subir `.env`, `.env.tenant-b` ni `tenant_auth.json` a Git. El último contiene sales y hashes de contraseña, no contraseñas en texto plano; sigue siendo privado. La instalación requiere Docker Desktop, el `.env` autorizado y n8n ejecutándose para sus módulos.

## Alcance y limitaciones

Es una implementación local académica de aislamiento por instancia (silo), no un servicio SaaS listo para producción. Una cuenta por espacio, sin alta pública ni gestión de usuarios. Las sesiones y revisiones caducan y se pierden al reiniciar sus procesos. El segundo espacio utiliza datos ficticios, no un segundo proyecto Supabase desplegado. Para producción haría falta un almacén independiente por organización, autenticación individual, TLS, autorización por rol, políticas de red y auditoría/observabilidad separadas por organización. No se habilita registro de pagos desde la web. El diagrama AWS es una propuesta, no infraestructura contratada.
