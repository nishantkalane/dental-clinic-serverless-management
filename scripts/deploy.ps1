param(
    [Parameter(Mandatory = $true)][string]$StackName,
    [Parameter(Mandatory = $true)][string]$DBHost,
    [Parameter(Mandatory = $true)][string]$DBUser,
    [Parameter(Mandatory = $true)][string]$DBPassword,
    [string]$DBName = "dental_clinic_db",
    [string]$Region = "ap-southeast-2"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Get-Command sam -ErrorAction SilentlyContinue)) {
    throw "AWS SAM CLI is required. Install it before deploying."
}

sam build --template infrastructure/template.yaml
sam deploy `
    --template-file .aws-sam/build/template.yaml `
    --stack-name $StackName `
    --region $Region `
    --capabilities CAPABILITY_IAM `
    --parameter-overrides `
        DBHost=$DBHost `
        DBUser=$DBUser `
        DBPassword=$DBPassword `
        DBName=$DBName
