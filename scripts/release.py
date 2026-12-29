import os
import sys
import json
import subprocess
import requests
from datetime import datetime, timedelta
from dataclasses import dataclass
import telegram

GITHUB_TOKEN=os.environ.get("GITHUB_TOKEN")
TELEGRAM_TOKEN=os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID=os.environ.get("TELEGRAM_CHAT_ID")
REPO=os.environ.get("GITHUB_REPOSITORY", "alanchen/WebRTC")

@dataclass
class NextReleaseResult:
    version: int
    releaseDate: datetime
    branch: str

@dataclass
class BuildMetadata:
    filename: str
    checksum: str
    commit: str
    branch: str

def getNextRelease():
    # 取得目前 repo 的最新 release 版本
    releases = requests.get(f"https://api.github.com/repos/{REPO}/releases", headers={'Authorization': f"token {GITHUB_TOKEN}"}).json()
    # 排除草稿：發版中途失敗留下的草稿不算已發佈
    releases = [r for r in releases if not r["draft"]]
    latestReleaseVersion = int(releases[0]["tag_name"].split(".")[0])
    print(f"Latest release in our repo: version {latestReleaseVersion}")

    # 只檢查下一個版本（current+1）是否已穩定
    nextVersion = latestReleaseVersion + 1
    print(f"Checking if M{nextVersion} is stable...")

    try:
        schedule = requests.get(f"https://chromiumdash.appspot.com/fetch_milestone_schedule?mstone={nextVersion}").json()
        if not schedule.get("mstones"):
            print(f"  M{nextVersion} not found in Chromium schedule")
            return None
        stableDate = datetime.fromisoformat(schedule["mstones"][0]["stable_date"])
        if datetime.today() >= (stableDate + timedelta(days=1)):
            milestoneInfo = requests.get(f"https://chromiumdash.appspot.com/fetch_milestones?mstone={nextVersion}").json()
            branch = "branch-heads/" + milestoneInfo[0]["webrtc_branch"]
            print(f"  M{nextVersion} is stable (since {stableDate}), will build")
            return NextReleaseResult(version=nextVersion, releaseDate=stableDate, branch=branch)
        else:
            print(f"  M{nextVersion} not yet stable (expected {stableDate})")
            return None
    except Exception as e:
        print(f"  Error checking M{nextVersion}: {e}")
        return None

def buildWebRTC(branch):
    os.environ["BUILD_VP9"] = "true"
    os.environ["BRANCH"] = branch
    os.environ["IOS"] = "true"
    os.environ["MACOS"] = "false"
    os.environ["MAC_CATALYST"] = "false"

    return os.system('sh scripts/build.sh') == 0

def getBuildMetadata(outputDir):
    with open(f"{outputDir}/metadata.json", 'r') as f:
        jsonData = json.loads(f.read())
        return BuildMetadata(filename = jsonData['file'], checksum = jsonData['checksum'], commit = jsonData['commit'], branch = jsonData['branch'])

def createReleaseDraft(release, buildMetadata):
    body = f"Release notes: https://webrtc.googlesource.com/src.git/+log/refs/{buildMetadata.branch}/\n"
    body += f"WebRTC Branch: [{buildMetadata.branch}](https://chromium.googlesource.com/external/webrtc/+log/{buildMetadata.branch})\n"
    body += f"WebRTC Commit: `{buildMetadata.commit}`\n"
    body += f"SHA 256 checksum: `{buildMetadata.checksum}`"

    fields = { 
        'name': f'M{release.version}',
        'tag_name': f'{release.version}.0.0',
        'draft': True,
        'body': body
    }
    headers = {'accept': 'application/vnd.github.v3+json', 'Authorization': f'token {GITHUB_TOKEN}'}
    return requests.post(f"https://api.github.com/repos/{REPO}/releases", json = fields, headers = headers).json()

def uploadReleaseAsset(url, assetLocalPath, assetName):
    url = url.replace(u'{?name,label}','')
    fileToUpload = open(assetLocalPath, 'rb')  
    size = os.stat(assetLocalPath).st_size
    params = {'name': assetName}
    headers = {'Authorization': f'token {GITHUB_TOKEN}', 'Content-Length': str(size), 'Content-Type': 'Application/zip'}
    response = requests.post(url, params = params, data = fileToUpload, headers = headers)
    success = response.status_code == requests.codes.created
    if not success:
        print(response)
    return success

def git(*args):
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()

def publishRelease(releaseURL, commit):
    # 公開草稿時才會建立 tag，target_commitish 讓 tag 指到已更新 Package.swift 的 commit
    headers = {'accept': 'application/vnd.github.v3+json', 'Authorization': f'token {GITHUB_TOKEN}'}
    response = requests.patch(releaseURL, json = {'draft': False, 'target_commitish': commit}, headers = headers)
    success = response.status_code == requests.codes.ok
    if not success:
        print(response, response.text)
    return success

if __name__ == "__main__":
    if not GITHUB_TOKEN:
        print("❌ GITHUB_TOKEN environment variable is not provided")
        os._exit(os.EX_SOFTWARE)

    # Get next release details
    print("➡️ Fetching latest stable release...")
    nextRelease = getNextRelease()

    # 只檢查有沒有新版，結果寫給 workflow 決定要不要用 macOS 機器 build
    if "--check" in sys.argv:
        shouldBuild = "true" if nextRelease else "false"
        print(f"should_build={shouldBuild}")
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"should_build={shouldBuild}\n")
        sys.exit(0)

    if nextRelease is None:
        print("ℹ️  No new stable version available. Skipping build")
        os._exit(os.EX_OK)

    print(f"✅ {nextRelease}\n")
    print(f"✅ Will build M{nextRelease.version}")

    # Build WebRTC Frameworks
    print("➡️ Building WebRTC Library...")
    buildSuccess = buildWebRTC(nextRelease.branch)
    if not buildSuccess:
        print("❌ WebRTC Build Failed")
        os._exit(os.EX_SOFTWARE)
        
    print("✅ WebRTC build successful\n")

    # Get metadata build file - it has all the information needed about the build
    outputDir="src/out"
    buildMetadata = getBuildMetadata(outputDir)
    print(buildMetadata)

    # Create new release draft
    print("➡️ Creating new release draft...")
    githubReleaseDraft = createReleaseDraft(nextRelease ,buildMetadata)

    # Upload asset to github
    print("➡️ Uploading asset to github...")
    assetName = f"WebRTC-M{nextRelease.version}.xcframework.zip"
    assetPath = os.path.join(outputDir, buildMetadata.filename)
    uploadURL = githubReleaseDraft['upload_url']
    uploadResult = uploadReleaseAsset(uploadURL, assetPath, assetName)

    if not uploadResult:
        print("❌ Failed uploading asset to github")
        os._exit(os.EX_SOFTWARE)

    print(f"✅ Successfully created new draft release in github: {githubReleaseDraft['url']}")

    # Change code
    print("➡️ Applying code changes...")
    os.system(f"sed -i '' -E 's/[0-9]+.0.0\/WebRTC-M[0-9]+/{nextRelease.version}.0.0\/WebRTC-M{nextRelease.version}/g' Package.swift WebRTC-lib.podspec")
    os.system(f"sed -i '' -E 's/checksum: \"[0-9a-f]+\"/checksum: \"{buildMetadata.checksum}\"/g' Package.swift WebRTC-lib.podspec ")
    os.system(f"sed -i '' -E 's/.upToNextMajor\\(\"[0-9]+.0.0/.upToNextMajor\\(\"{nextRelease.version}.0.0/g' README.md")
    os.system(f"sed -i '' -E 's/spec.version      = \"[0-9]+.0.0\"/spec.version      = \"{nextRelease.version}.0.0\"/g' WebRTC-lib.podspec")
    cartageFile = open("WebRTC.json", 'r')

    cartageJSON = json.loads(cartageFile.read())
    cartageJSON[f'{nextRelease.version}.0.0'] = f'https://github.com/{REPO}/releases/download/{nextRelease.version}.0.0/WebRTC-M{nextRelease.version}.xcframework.zip'
    cartageFile.close()
    cartageJSONWrite = open("WebRTC.json", 'w')
    cartageJSONWrite.write(json.dumps(cartageJSON, indent=4, sort_keys=True))
    cartageJSONWrite.close()


    # 先推送新版設定，再公開 release，順序不能對調
    print("➡️ Commiting and pushing code to remote...")
    git("add", "Package.swift", "WebRTC-lib.podspec", "README.md", "WebRTC.json")
    git("commit", "--allow-empty", "-m", f"Updated files for release M{nextRelease.version}")
    git("push", "origin", "HEAD:latest")

    # Publish release
    print("➡️ Publishing release...")
    if not publishRelease(githubReleaseDraft['url'], git("rev-parse", "HEAD")):
        print("❌ Failed publishing release in github")
        os._exit(os.EX_SOFTWARE)

    # Notify about the new release via Telegram bot
    if TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
        print("➡️ Sending Telegram notification...")
        bot = telegram.Bot(token=TELEGRAM_TOKEN)
        message = f"New WebRTC Release M{nextRelease.version} is now available.\nCheck the release here: https://github.com/{REPO}/releases/tag/{nextRelease.version}.0.0"
        bot.send_message(chat_id=TELEGRAM_CHAT_ID, text=message)

    print(f"✅ Done")
