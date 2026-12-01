# Database Setup Guide

## MySQL/MariaDB Installation

### For Debian/Ubuntu:

```bash
# Update package list
sudo apt update

# Install MySQL server
sudo apt install mysql-server -y

# Or install MariaDB (MySQL-compatible)
sudo apt install mariadb-server -y

# Start MySQL service
sudo systemctl start mysql
# or
sudo systemctl start mariadb

# Enable MySQL to start on boot
sudo systemctl enable mysql
# or
sudo systemctl enable mariadb

# Secure MySQL installation (optional but recommended)
sudo mysql_secure_installation
```

### For CentOS/RHEL:

```bash
# Install MySQL
sudo yum install mysql-server -y

# Start MySQL
sudo systemctl start mysqld
sudo systemctl enable mysqld
```

## Database Setup

### Option 1: Automated Setup (Recommended)

Run the setup script:

```bash
cd /var/www/html/livekit/database
sudo ./setup_database.sh
```

The script will:
1. Create the `call_management` database
2. Create the `dtel` user with password `Dtel@123`
3. Import the database schema
4. Grant necessary privileges

### Option 2: Manual Setup

1. **Login to MySQL as root:**
```bash
sudo mysql -u root
# or if you have a root password:
sudo mysql -u root -p
```

2. **Create database:**
```sql
CREATE DATABASE call_management CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

3. **Create user:**
```sql
CREATE USER 'dtel'@'localhost' IDENTIFIED BY 'Dtel@123';
GRANT ALL PRIVILEGES ON call_management.* TO 'dtel'@'localhost';
FLUSH PRIVILEGES;
EXIT;
```

4. **Import schema:**
```bash
cd /var/www/html/livekit/database
mysql -u dtel -pDtel@123 call_management < livekit_operational.sql
```

## Verify Installation

```bash
# Check MySQL version
mysql --version

# Check MySQL service status
sudo systemctl status mysql

# Test connection
mysql -u dtel -pDtel@123 -e "SHOW DATABASES;"

# List tables in call_management database
mysql -u dtel -pDtel@123 call_management -e "SHOW TABLES;"
```

## Configuration

Update `config.yaml` with database credentials:

```yaml
database:
  host: "localhost"
  port: 3306
  user: "dtel"
  password: "Dtel@123"
  database: "call_management"
  charset: "utf8mb4"
  pool_min_size: 15
  pool_max_size: 50
```

## Troubleshooting

### Connection refused:
```bash
# Check if MySQL is running
sudo systemctl status mysql

# Start MySQL if not running
sudo systemctl start mysql
```

### Access denied:
- Verify username and password in `config.yaml`
- Check user privileges: `SHOW GRANTS FOR 'dtel'@'localhost';`

### Database not found:
- Run the setup script: `sudo ./setup_database.sh`
- Or manually create: `CREATE DATABASE call_management;`

## Production Recommendations

1. **Change default password** - Use a strong password for production
2. **Configure MySQL** - Edit `/etc/mysql/mysql.conf.d/mysqld.cnf`:
   ```ini
   max_connections = 200
   innodb_buffer_pool_size = 1G
   ```
3. **Enable slow query log** for performance monitoring
4. **Set up backups** - Regular database backups
5. **Firewall** - Only allow localhost connections for security

