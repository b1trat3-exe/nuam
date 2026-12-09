# Usa PyMySQL como driver de MySQL/MariaDB (el mismo de la versión Flask).
try:
    import pymysql
    pymysql.version_info = (2, 2, 1, "final", 0)   # Django exige mysqlclient >= 2.2.1
    pymysql.install_as_MySQLdb()
except ImportError:
    pass
