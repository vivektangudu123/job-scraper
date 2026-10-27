-- The daily scraper's human review queue (SCR-1).

-- A scraped posting can become an application too.
ALTER TYPE "ApplicationOrigin" ADD VALUE 'SCRAPER';

CREATE TYPE "ScrapedJobStatus" AS ENUM ('PENDING', 'DRAFTING', 'DRAFTED', 'APPROVED', 'REJECTED');

CREATE TABLE "ScrapedJob" (
    "id" TEXT NOT NULL,
    "dedupeKey" TEXT NOT NULL,
    "source" TEXT NOT NULL DEFAULT '',
    "sourceName" TEXT NOT NULL DEFAULT '',
    "externalId" TEXT NOT NULL DEFAULT '',
    "title" TEXT NOT NULL DEFAULT '',
    "company" TEXT NOT NULL DEFAULT '',
    "location" TEXT NOT NULL DEFAULT '',
    "salary" TEXT NOT NULL DEFAULT '',
    "postedAt" TIMESTAMP(3),
    "url" TEXT NOT NULL DEFAULT '',
    "description" TEXT NOT NULL DEFAULT '',
    "matchedQuery" TEXT NOT NULL DEFAULT '',
    "experienceReason" TEXT NOT NULL DEFAULT '',
    "profile" TEXT NOT NULL DEFAULT '',
    "status" "ScrapedJobStatus" NOT NULL DEFAULT 'PENDING',
    "error" TEXT,
    "applicationId" TEXT,
    "reviewedAt" TIMESTAMP(3),
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "ScrapedJob_pkey" PRIMARY KEY ("id")
);

CREATE UNIQUE INDEX "ScrapedJob_dedupeKey_key" ON "ScrapedJob"("dedupeKey");
CREATE UNIQUE INDEX "ScrapedJob_applicationId_key" ON "ScrapedJob"("applicationId");
CREATE INDEX "ScrapedJob_status_createdAt_idx" ON "ScrapedJob"("status", "createdAt");

ALTER TABLE "ScrapedJob" ADD CONSTRAINT "ScrapedJob_applicationId_fkey" FOREIGN KEY ("applicationId") REFERENCES "Application"("id") ON DELETE SET NULL ON UPDATE CASCADE;
