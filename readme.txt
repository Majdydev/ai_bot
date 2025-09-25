# Navigate to your project folder
cd "C:\Users\aymen lou\Desktop\Ai_Bot"

# Remove any existing broken .venv folder
Remove-Item -Recurse -Force .venv -ErrorAction SilentlyContinue

# Create new virtual environment
python -m venv .venv

# Activate the environment
.\.venv\Scripts\Activate.ps1

# Upgrade pip
python -m pip install --upgrade pip

# Install your requirements
pip install -r requirements.txt

# Verify installation
pip list



Method 2: If PowerShell gives execution policy errors

# Set execution policy for current user
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# Then try activating again
.\.venv\Scripts\Activate.ps1


Method 3: Alternative activation (if .ps1 doesn't work)

# Use the batch file instead
.\.venv\Scripts\activate.bat

# Or run Python directly from venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt


Method 4: Using virtualenv (if venv fails)

# Install virtualenv globally
pip install virtualenv

# Create environment
virtualenv .venv

# Activate
.\.venv\Scripts\activate